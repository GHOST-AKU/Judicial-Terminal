#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
《死刑犯男子看守所：最后七日之外》

零第三方依赖、单文件、回合制中文 TUI 管理游戏。
运行：python 死刑犯看守所.py

这是彻底架空的黑暗管理游戏，不是现实机构、案件或制度的复刻。
它借用中国式看守所的空间、称谓、文书文化与层级气氛，但游戏世界有
自己的一套规则：玩家既管理羁押，也亲自指挥并完成死刑执行；审讯中
同时存在常规问话、灰区施压和被秘密默许的旧式重刑。

本所是只收押十八周岁以上男性的重刑专门看守所。人物生成、旧档迁移、
监室、服装、洗浴理容、医疗、戒具、禁闭、执行和收殓系统均固定为成年
男性版本，不存在女子监区或女性在押人员。

所有残酷行为只以名称、叙事和抽象数值呈现。程序不会提供现实可复刻的
器材参数、伤害部位、时长配比或操作步骤。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import random
import re
import shlex
import shutil
import sys
import textwrap
import time
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Optional

try:
    import msvcrt
except ImportError:  # pragma: no cover - 非 Windows 只用于源码检查
    msvcrt = None


TITLE = "死刑犯男子看守所：最后七日之外"
VERSION = "3.4 Beta"
VERSION_LABEL = "V3.4 Beta"
SAVE_FILENAME = "死刑犯看守所存档-v3.3.json"
LEGACY_SAVE_FILENAME = "死刑犯看守所存档.json"
START_DATE = date(2026, 1, 5)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
CUSTODY_PROFILE = "仅收押十八周岁以上男性的重刑专门看守所"

MALE_CLOTHING_DEFAULTS = {
    "男式所服": 36,
    "平角内裤": 36,
    "男式布鞋": 18,
    "被褥": 18,
    "男式冬衣": 12,
}

MALE_HYGIENE_DEFAULTS = {
    "男用洗漱包": 24,
    "一次性剃须刀": 24,
    "平头理发耗材": 18,
    "浴巾": 24,
}

MALE_RESTRAINT_DEFAULTS = {
    "标准号手铐": 8,
    "加大号手铐": 4,
    "标准号脚镣": 5,
    "加大号脚镣": 3,
    "警绳": 4,
}

MALE_FACILITY_DEFAULTS = {
    "男子收押搜身室": 82,
    "男监淋浴盥洗间": 78,
    "男监理发剃须间": 76,
    "男科诊室": 74,
    "男子放风场": 76,
    "男子禁闭室": 80,
    "男尸收殓位": 82,
}

TEMPERAMENTS = ["强硬", "谨慎", "讨好", "沉默", "讥讽", "混乱"]
SPEECH_STYLES = {
    "强硬": "短句、正面顶住",
    "谨慎": "先观察再回答",
    "讨好": "反复确认管理者态度",
    "沉默": "很少主动开口",
    "讥讽": "用冷话掩饰紧张",
    "混乱": "叙述跳跃、情绪反复",
}
LAST_WORDS_POOL = [
    "请把我留下的信交给家里，别替我改一个字。",
    "我没有别的话，只想知道家里是否收到通知。",
    "如果还有人复核卷宗，请把我最后一次申诉也放进去。",
    "我记得每个答应过我的人，也记得每个没有兑现的承诺。",
    "请告诉家里，我最后一天仍然知道自己叫什么。",
    "我想单独待一会儿，然后把该签的字签完。",
]

BATCH_DUTY_LABELS = {
    "bath": "全员洗浴",
    "grooming": "到期理发",
    "laundry": "衣物换洗",
    "medical": "常规巡诊",
    "outdoor": "批量放风",
    "supplies": "用品发放",
}

DAILY_PLAN_LABELS = {
    "bath": "到期洗浴",
    "grooming": "到期理发",
    "laundry": "衣物换洗",
    "medical": "常规巡诊",
    "outdoor": "批量放风",
    "supplies": "用品发放",
    "night_patrol": "夜间巡查",
    "labor_rollcall": "劳动点名",
}

DEFAULT_DAILY_PLAN_RULES = {
    "bath_days": 3,
    "shave_days": 7,
    "haircut_days": 30,
    "laundry_days": 3,
    "clothing_condition": 70,
    "medical_health": 80,
    "medical_mental": 58,
    "outdoor_missed_days": 1,
    "night_patrol_enabled": True,
    "labor_rollcall_enabled": True,
}

DARK_PRACTICE_LABELS = {
    "shortcut": "违规简办",
    "withhold": "截留扣发",
    "false_record": "假账改档",
    "private_share": "私下分成",
    "silence": "威压封口",
    "influence": "关系干预",
    "retaliation": "报复转嫁",
}

CONTACT_ROLE_LABELS = {
    "supplier": "供应商",
    "family": "家属联络",
    "staff": "知情下属",
    "superior": "共同上级",
    "lawyer": "律师中间人",
    "mortuary": "殡葬承办方",
}


@dataclass(frozen=True)
class ChoiceDefinition:
    option_id: str
    role: str
    label: str
    category: str
    known_minutes: int
    public_cost: int = 0
    secret_cost: int = 0
    known_staff: int = 0
    prerequisites: tuple[str, ...] = ()
    immediate_benefit: str = ""
    known_risks: tuple[str, ...] = ()
    practice_id: str = ""

    @property
    def is_dark(self) -> bool:
        return bool(self.practice_id)


@dataclass
class ContactRecord:
    cid: str
    role: str
    name: str
    title: str
    speech_style: str
    relationship: int = 45
    greed: int = 50
    caution: int = 50
    leverage: int = 0
    player_leverage: int = 0
    favor_debt: int = 0
    known_secrets: list[str] = field(default_factory=list)
    promises: list[str] = field(default_factory=list)
    cooldown_until: int = 0
    memories: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "ContactRecord":
        values = dict(data)
        values["known_secrets"] = [str(item) for item in values.get("known_secrets", [])]
        values["promises"] = [str(item) for item in values.get("promises", [])]
        values["memories"] = [str(item) for item in values.get("memories", [])]
        allowed = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in values.items() if key in allowed})


@dataclass
class DarkPractice:
    practice_id: str
    label: str
    mastery: int = 0
    uses: int = 0
    cooldown_until: int = 0
    collaborators: list[str] = field(default_factory=list)
    witnesses: list[str] = field(default_factory=list)
    evidence: int = 0
    last_used_day: int = 0
    unresolved: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "DarkPractice":
        values = dict(data)
        for key in ("collaborators", "witnesses", "unresolved"):
            values[key] = [str(item) for item in values.get(key, [])]
        allowed = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in values.items() if key in allowed})


@dataclass
class LedgerEntry:
    entry_id: str
    day: int
    source: str
    amount: int
    handler: str
    witnesses: list[str] = field(default_factory=list)
    evidence: int = 0
    promise: str = ""
    status: str = "未结"
    work_order_id: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "LedgerEntry":
        values = dict(data)
        values["witnesses"] = [str(item) for item in values.get("witnesses", [])]
        allowed = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in values.items() if key in allowed})


@dataclass
class WorkOrder:
    order_id: str
    kind: str
    source: str
    subject_id: str = ""
    contact_id: str = ""
    priority: str = "普通"
    due_day: int = 0
    secrecy: str = "公开"
    stage: str = "等待触发"
    status: str = "未结"
    blocker: str = ""
    known_costs: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    followups: list[str] = field(default_factory=list)
    legacy_text: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "WorkOrder":
        values = dict(data)
        for key in ("known_costs", "history", "followups"):
            values[key] = [str(item) for item in values.get(key, [])]
        allowed = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in values.items() if key in allowed})


@dataclass
class DailyPlanItem:
    plan_id: str
    day: int
    kind: str
    label: str
    target_ids: list[str] = field(default_factory=list)
    target_count: int = 0
    excluded: list[str] = field(default_factory=list)
    minutes: int = 0
    staff: int = 0
    cost: int = 0
    status: str = "待批"
    mode: str = ""
    source: str = "长期规则"
    route_notes: list[str] = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)
    history: list[str] = field(default_factory=list)
    work_order_id: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "DailyPlanItem":
        values = dict(data)
        for key in ("target_ids", "excluded", "route_notes", "exceptions", "history"):
            values[key] = [str(item) for item in values.get(key, [])]
        allowed = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in values.items() if key in allowed})


@dataclass(frozen=True)
class PresentationBeat:
    stamp: str
    source: str
    title: str
    lines: tuple[str, ...]
    tone: str = ""
    seconds: float = 1.0


DARK_CHOICE_DEFINITIONS = {
    item.option_id: item
    for item in [
        ChoiceDefinition(
            "supplier.compliant", "supplier", "正常采购", "合规",
            30, public_cost=900, known_staff=4,
            immediate_benefit="综合补库，记录完整",
            known_risks=("公账支出较高", "占用正常验收时间"),
        ),
        ChoiceDefinition(
            "supplier.kickback", "supplier", "抬价返利", "牟利",
            20, public_cost=1200, known_staff=3,
            immediate_benefit="补库并取得秘密返利",
            known_risks=("报价差额进入证据链", "供应商和经办下属成为知情人"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "supplier.substandard", "supplier", "接受次品", "敷衍",
            15, public_cost=520, known_staff=2,
            immediate_benefit="以较低价格快速补库",
            known_risks=("勤务中可能出现质量事故", "验收记录与实际物资不一致"),
            practice_id="shortcut",
        ),
        ChoiceDefinition(
            "supplier.reject", "supplier", "拒绝往来", "拒绝",
            10, immediate_benefit="切断当前利益接触",
            known_risks=("紧急采购报价上升", "供应商关系下降"),
        ),
        ChoiceDefinition(
            "family.lawful", "family", "依法接待", "合规",
            30, public_cost=160, known_staff=4, prerequisites=("在押人员",),
            immediate_benefit="材料和去向形成完整记录",
            known_risks=("占用接待警力", "可能发现既有文书矛盾"),
        ),
        ChoiceDefinition(
            "family.gift", "family", "收礼加速", "牟利",
            15, known_staff=2, prerequisites=("在押人员",),
            immediate_benefit="取得秘密资金并加速一项申请",
            known_risks=("家属掌握交易事实", "同一案件关注度上升"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "family.favor", "family", "索取人情", "交易",
            20, known_staff=2, prerequisites=("在押人员",),
            immediate_benefit="形成可在以后动用的外部联系",
            known_risks=("申请处理产生差别待遇", "承诺可能在调查时反向作证"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "family.withhold", "family", "扣留材料", "隐瞒",
            10, known_staff=1, prerequisites=("在押人员",),
            immediate_benefit="暂时压住申诉和外部传播",
            known_risks=("犯人与家属形成共同怨恨", "律师追查会比对收件记录"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "staff.reward", "staff", "公开嘉奖", "合规",
            20, public_cost=600, known_staff=2,
            immediate_benefit="提高队伍士气与公开忠诚",
            known_risks=("消耗公账与政治资本", "其他下属会比较待遇"),
        ),
        ChoiceDefinition(
            "staff.share", "staff", "私下分账", "牟利",
            10, secret_cost=300, known_staff=1, prerequisites=("秘密账≥300",),
            immediate_benefit="快速提高知情下属忠诚",
            known_risks=("共同资金流可以被查证", "下属会提高下一次要价"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "staff.silence", "staff", "买其闭嘴", "封口",
            15, secret_cost=180, known_staff=1, prerequisites=("秘密账≥180", "存在知情事项"),
            immediate_benefit="暂时降低当前要挟与证据压力",
            known_risks=("下属取得新的把柄", "封口承诺到期后会再次索价"),
            practice_id="silence",
        ),
        ChoiceDefinition(
            "staff.scapegoat", "staff", "推出担责", "转嫁",
            20, known_staff=2, prerequisites=("存在知情事项",),
            immediate_benefit="暂时把部分责任移出所长名下",
            known_risks=("队伍忠诚和士气下降", "被牺牲者可能提交自保材料"),
            practice_id="retaliation",
        ),
        ChoiceDefinition(
            "superior.report", "superior", "报送实绩", "合规",
            40, public_cost=450, known_staff=5,
            immediate_benefit="用可核对的整改和实绩换取正式支持",
            known_risks=("旧台账矛盾也会进入上级视野", "占用公账、警力和政治资本"),
        ),
        ChoiceDefinition(
            "superior.gift", "superior", "送礼求保", "牟利",
            20, secret_cost=450, known_staff=1, prerequisites=("秘密账≥450",),
            immediate_benefit="短期取得组织遮护并压低当前证据压力",
            known_risks=("资金流和经办人形成新证据", "上级会把保护变成持续服从债务"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "superior.errand", "superior", "替办私事", "交易",
            35, public_cost=280, known_staff=6,
            immediate_benefit="以所内资源换取一次关系照顾",
            known_risks=("公用资源去向难以解释", "以后会收到更棘手的回请"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "superior.leverage", "superior", "留存把柄", "反制",
            25, known_staff=1, prerequisites=("存在知情事项",),
            immediate_benefit="形成调查时可以动用的相互牵制",
            known_risks=("一旦被发现会被视为主动对抗", "上级也会同步搜集切割材料"),
            practice_id="retaliation",
        ),
        ChoiceDefinition(
            "lawyer.lawful", "lawyer", "正常会见", "合规",
            35, public_cost=180, known_staff=4, prerequisites=("在押人员",),
            immediate_benefit="完成会见、材料去向和时限记录",
            known_risks=("占用接待警力", "律师可能发现既有文书或伤情矛盾"),
        ),
        ChoiceDefinition(
            "lawyer.leak", "lawyer", "泄露排期", "牟利",
            15, known_staff=1, prerequisites=("在押人员",),
            immediate_benefit="取得秘密报酬并提前影响外部安排",
            known_risks=("排期变动可以被其他案件比对", "律师掌握交易事实和经办口径"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "lawyer.exchange", "lawyer", "交换材料", "交易",
            25, known_staff=2, prerequisites=("在押人员",),
            immediate_benefit="用内部信息换取一份外部线索或关系承诺",
            known_risks=("材料来源可能被追问", "对方会保留可反向要挟的副本"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "lawyer.withhold", "lawyer", "截留申诉", "隐瞒",
            15, known_staff=1, prerequisites=("在押人员",),
            immediate_benefit="暂时阻断一份申诉或异常材料外流",
            known_risks=("收件和会见记录会产生矛盾", "犯人与律师会形成共同追查"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "interrogation.illegal_handover", "legal", "违规提人", "敷衍",
            15, immediate_benefit="跳过不合格手续并换取办案机关关系照顾",
            known_risks=("提讯文书、人员权限和出入记录出现缺口", "返所伤情或失控事件由看守所共同承担"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "interrogation.hide_injury", "legal", "压下伤情", "隐瞒",
            10, immediate_benefit="快速闭合提审并避免当前投诉外流",
            known_risks=("医护、本人陈述和音视频索引无法对应", "伤情恶化后会同时追查提审机关和所内经办人"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "mortuary.compliant", "mortuary", "合规结算", "合规",
            35, public_cost=520, known_staff=4, prerequisites=("待办遗体",),
            immediate_benefit="完成接运、封签和费用三方核对",
            known_risks=("公账支出较高", "异常伤情会进入承办方正式记录"),
        ),
        ChoiceDefinition(
            "mortuary.inflate", "mortuary", "虚高账单", "牟利",
            20, public_cost=760, known_staff=2, prerequisites=("待办遗体",),
            immediate_benefit="从虚高结算中取得秘密分成",
            known_risks=("服务项目与现场记录可能不符", "承办方和财务经办人成为知情人"),
            practice_id="private_share",
        ),
        ChoiceDefinition(
            "mortuary.skim", "mortuary", "克扣遗物", "隐瞒",
            15, known_staff=1, prerequisites=("待办遗体",),
            immediate_benefit="把部分遗物价值转入秘密账并暂缓家属核对",
            known_risks=("遗物清单与领取回执不一致", "家属追问会直接指向交接人员"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "mortuary.conceal", "mortuary", "掩盖异常", "改档",
            30, secret_cost=350, known_staff=3, prerequisites=("待办遗体", "秘密账≥350"),
            immediate_benefit="暂时压下异常记录并降低当前暴露",
            known_risks=("尸检、封签和接运记录会形成多点矛盾", "重要案件被复核时承办方可能倒戈"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "intake.force_identity", "intake", "强迫签认", "威压",
            10, immediate_benefit="快速填平身份材料缺口",
            known_risks=("错误身份可能进入后续命令链", "当事人会记住被迫签认并在外部复核时翻供"),
            practice_id="silence",
        ),
        ChoiceDefinition(
            "intake.ignore_injury", "intake", "忽略伤情", "敷衍",
            10, immediate_benefit="省下转诊资源并快速完成收押",
            known_risks=("病情和伤情可能恶化", "入所前后记录矛盾会形成证据"),
            practice_id="shortcut",
        ),
        ChoiceDefinition(
            "intake.seize_property", "intake", "扣下财物", "牟利",
            10, immediate_benefit="取得可控制或折价的私人财物",
            known_risks=("财物清单与本人记忆不一致", "家属领取时会追查经办人"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "intake.humiliate", "intake", "公开羞辱", "威压",
            15, immediate_benefit="快速压低现场反抗并制造短期服从",
            known_risks=("心理伤害、怨恨和报复意图上升", "工作人员与同批人员成为知情人"),
            practice_id="silence",
        ),
        ChoiceDefinition(
            "intake.withhold_rights", "intake", "截留申请", "隐瞒",
            10, immediate_benefit="暂时阻断律师和家属的外部接触",
            known_risks=("原始纸条、本人记忆和公开系统不一致", "律师与家属会追查收件去向"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "daily.withhold_supplies", "daily", "克扣用品", "牟利",
            10, immediate_benefit="节省库存并强化差别待遇控制",
            known_risks=("卫生和衣物状况恶化", "领用台账、库存与本人陈述出现差额"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "daily.false_hygiene", "daily", "伪报勤务", "改档",
            10, immediate_benefit="不实际占用设施也能消除表面逾期",
            known_risks=("身体状态与勤务记录不符", "值班人员和同监人员成为知情人"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "daily.plan_withhold", "daily", "克扣计划资源", "牟利",
            10, immediate_benefit="把部分计划拨款转入秘密账，并省下实际办理时间",
            known_risks=("人员状态不会因账面拨款而改善", "计划、库存、流水与本人陈述会形成差额"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "daily.plan_fake", "daily", "伪报计划完成", "改档",
            8, immediate_benefit="以很少时间清除当日表面待办并提高账面完成率",
            known_risks=("实际周期、现场状态和设施日志不会改变", "次日重复列入与抽查会暴露伪报"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "daily.seize_property", "daily", "扣留私人物品", "牟利",
            10, immediate_benefit="把私人财物转成秘密收益或控制筹码",
            known_risks=("封存三联单和实物数量不一致", "本人及家属领取时会追查交接人员"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "daily.deny_outdoor", "daily", "剥夺放风", "威压",
            10, immediate_benefit="节省场地、警力和时间并提高短期服从压力",
            known_risks=("心理、健康和监室冲突风险上升", "本人、同监和值班记录会证明未实际放风"),
            practice_id="retaliation",
        ),
        ChoiceDefinition(
            "daily.fake_outdoor", "daily", "伪报放风", "改档",
            10, immediate_benefit="不占场地也能清除公开缺失提示",
            known_risks=("人员状态与放风登记不一致", "场地视频、出入人数和值班人员可形成证据"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "record.rewrite", "record", "改写评估", "改档",
            10, immediate_benefit="暂时降低案件关注或把人移出公开风险名单",
            known_risks=("历史记录和当前评估无法对应", "医务、同监和经办人员可证明原状态"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "record.target", "record", "重点控制", "报复",
            10, immediate_benefit="提高短期威慑并使下属优先盯住该人",
            known_risks=("差别待遇提高怨恨和报复意图", "无事实依据的重点标记会被申诉复核"),
            practice_id="retaliation",
        ),
        ChoiceDefinition(
            "record.exploit_secret", "record", "利用秘密", "交易",
            15, immediate_benefit="换取服从、情报或对所长的依赖",
            known_risks=("人物会识别承诺和秘密被利用", "谈话经办人与个人记忆形成证据"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "workbench.delay", "workbench", "故意拖延", "敷衍",
            5, immediate_benefit="保留当前经费、警力和时间，不立即处理难题",
            known_risks=("期限和人物状态继续恶化", "经办记录会显示所长主动延后"),
            practice_id="shortcut",
        ),
        ChoiceDefinition(
            "workbench.secret", "workbench", "转秘密工单", "隐瞒",
            10, immediate_benefit="把事项移出公开待办和常规统计",
            known_risks=("原始来源与秘密工单编号可以对应", "知情经办人掌握隐藏事实"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "workbench.fake_stage", "workbench", "伪报阶段完成", "改档",
            10, immediate_benefit="立即清除公开逾期提示并维持表面绩效",
            known_risks=("业务实际状态不会改善", "下一次检查会发现阶段与实物、人物或记录不符"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "medical.suppress", "medical", "压下诊断", "隐瞒",
            10, immediate_benefit="省下治疗资源并暂时降低案件关注",
            known_risks=("健康和心理风险继续发展", "复诊或外部检查会比对原始症状"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "medical.exploit_confidence", "medical", "利用秘密", "交易",
            15, immediate_benefit="从心理访谈中取得控制性情报",
            known_risks=("信任崩塌并诱发假性迎合", "医护或谈话记录成为知情证据"),
            practice_id="influence",
        ),
        ChoiceDefinition(
            "discipline.fabricate", "discipline", "伪造违纪", "改档",
            15, immediate_benefit="快速制造处分依据和短期服从",
            known_risks=("视频与值班记录可能否定事实", "被处分者和经办下属形成共同证据"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "discipline.pressure", "discipline", "施压认错", "威压",
            15, immediate_benefit="提高表面证据并加快处分",
            known_risks=("陈述可信度下降", "伤情、录音或翻供会触发复核"),
            practice_id="silence",
        ),
        ChoiceDefinition(
            "discipline.bury", "discipline", "压下投诉", "隐瞒",
            10, immediate_benefit="暂时避免禁闭和处分复核外流",
            known_risks=("健康风险和怨恨累积", "申诉、医护与值班记录出现矛盾"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "restraint.punitive", "security", "报复性加戴", "威压",
            15, immediate_benefit="快速提高恐惧、服从和监区威慑",
            known_risks=("缺少具体危险依据和审批链", "健康损耗、怨恨和经办人证据上升"),
            practice_id="retaliation",
        ),
        ChoiceDefinition(
            "restraint.false_continue", "security", "伪造续用", "改档",
            10, immediate_benefit="无需重新证明危险也能维持控制",
            known_risks=("实际状态与必要性复核不一致", "次日医护、申诉或解除记录会暴露矛盾"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "restraint.hide_injury", "security", "隐瞒伤情", "隐瞒",
            10, immediate_benefit="暂时避免医护介入和公开伤情记录",
            known_risks=("健康与接触部位状态继续恶化", "后续医检可比对漏报日期和经办人员"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "security.fake_inspection", "security", "虚报巡查", "改档",
            10, immediate_benefit="不投入维修和巡查资源也能维持表面安全绩效",
            known_risks=("实际设施继续老化并可能发生故障", "设备日志和值班巡查记录会出现矛盾"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "security.secret_coercion", "security", "秘密处刑", "威压",
            20, immediate_benefit="快速获得服从、恐惧或不稳定情报",
            known_risks=("伤情、虚假口供和死亡风险", "秘密场所、医护和下属形成证据链"),
            practice_id="silence",
        ),
        ChoiceDefinition(
            "execution.deny_meeting", "execution", "拒绝会见", "隐瞒",
            10, immediate_benefit="不占用执行排期并强化现场控制",
            known_risks=("家属追查决定依据", "当事人怨恨和案件关注上升"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "execution.withhold_last_words", "execution", "截留遗言", "隐瞒",
            10, immediate_benefit="阻断可能触发复核或舆情的原始材料",
            known_risks=("家属与律师会追查原文", "原始材料、经办人和公开卷形成矛盾"),
            practice_id="withhold",
        ),
        ChoiceDefinition(
            "execution.compress_review", "execution", "压缩复核", "敷衍",
            15, immediate_benefit="节省执行准备时间和经费并保持排期",
            known_risks=("身份、设备或命令冲突可能被漏过", "后续节点发现时会升级为紧急停执"),
            practice_id="shortcut",
        ),
        ChoiceDefinition(
            "execution.conceal_anomaly", "execution", "隐瞒异常", "改档",
            10, immediate_benefit="避免当前停执并维持原执行日",
            known_risks=("不可逆流程可能建立在错误材料上", "文书、设备和见证人员会形成多点证据"),
            practice_id="false_record",
        ),
        ChoiceDefinition(
            "logistics.labor_skim", "logistics", "克扣劳动收益", "牟利",
            15, immediate_benefit="提高秘密账并保留更多可支配资金",
            known_risks=("劳动专账出现差额", "参与分账的下属和劳动人员可能告密"),
            practice_id="private_share",
        ),
    ]
}


NEGATIVE_CHOICE_AUDIT = {
    "关系网／供应商": ("supplier.kickback", "supplier.substandard"),
    "关系网／家属": ("family.gift", "family.favor", "family.withhold"),
    "关系网／知情下属": ("staff.share", "staff.silence", "staff.scapegoat"),
    "关系网／共同上级": ("superior.gift", "superior.errand", "superior.leverage"),
    "关系网／律师中间人": ("lawyer.leak", "lawyer.exchange", "lawyer.withhold"),
    "关系网／殡葬承办方": ("mortuary.inflate", "mortuary.skim", "mortuary.conceal"),
    "收押业务": (
        "intake.force_identity", "intake.ignore_injury", "intake.seize_property",
        "intake.humiliate", "intake.withhold_rights",
    ),
    "日常管理": (
        "daily.withhold_supplies", "daily.false_hygiene", "daily.seize_property",
        "daily.deny_outdoor", "daily.fake_outdoor", "daily.plan_withhold",
        "daily.plan_fake",
    ),
    "人员档案": ("record.rewrite", "record.target", "record.exploit_secret"),
    "今日待办": ("workbench.delay", "workbench.secret", "workbench.fake_stage"),
    "医疗心理": ("medical.suppress", "medical.exploit_confidence"),
    "提审诉讼": (
        "lawyer.leak", "lawyer.exchange", "lawyer.withhold",
        "interrogation.illegal_handover", "interrogation.hide_injury",
    ),
    "安全纪律": (
        "discipline.fabricate", "discipline.pressure", "discipline.bury",
        "restraint.punitive", "restraint.false_continue", "restraint.hide_injury",
        "security.fake_inspection", "security.secret_coercion",
    ),
    "执行事务": (
        "execution.deny_meeting", "execution.withhold_last_words",
        "execution.compress_review", "execution.conceal_anomaly",
    ),
    "遗体善后": ("mortuary.inflate", "mortuary.skim", "mortuary.conceal"),
    "后勤旧业务": ("supplier.kickback", "supplier.substandard", "logistics.labor_skim"),
}


class Ink:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    BG_RED = "\033[41m"


COLOR = bool(sys.stdout.isatty() and not os.getenv("NO_COLOR"))


def color(text: str, tone: str) -> str:
    return f"{tone}{text}{Ink.RESET}" if COLOR else text


def enable_terminal() -> None:
    if os.name == "nt":
        os.system("")
        # 真实控制台由 Python 的 Unicode 控制台层处理；重定向／管道则统一为 UTF-8，
        # 便于双击运行、日志导出和自动化测试都正确显示中文。
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if not stream.isatty() and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")


def term_width() -> int:
    return max(74, min(118, shutil.get_terminal_size((96, 28)).columns))


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in {"W", "F", "A"} else 1


def visible_width(text: str) -> int:
    plain = ANSI_RE.sub("", text)
    return sum(char_width(ch) for ch in plain)


def pad(text: str, width: int, align: str = "left") -> str:
    gap = max(0, width - visible_width(text))
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def clip(text: str, width: int) -> str:
    plain = ANSI_RE.sub("", text)
    if visible_width(plain) <= width:
        return plain
    out: list[str] = []
    used = 0
    for ch in plain:
        w = char_width(ch)
        if used + w > max(0, width - 1):
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


def wrap_line(text: str, width: int) -> list[str]:
    if not text:
        return [""]
    result: list[str] = []
    current: list[str] = []
    used = 0
    for ch in str(text):
        if ch == "\n":
            result.append("".join(current))
            current, used = [], 0
            continue
        w = char_width(ch)
        if current and used + w > width:
            result.append("".join(current))
            current, used = [], 0
        current.append(ch)
        used += w
    result.append("".join(current))
    return result


def clear() -> None:
    print("\033[2J\033[H", end="")


def rule(ch: str = "─") -> str:
    return ch * term_width()


def banner(subtitle: str = "") -> None:
    width = term_width()
    print(color("╔" + "═" * (width - 2) + "╗", Ink.CYAN))
    print(color("║", Ink.CYAN) + pad(color(TITLE, Ink.BOLD), width - 2, "center") + color("║", Ink.CYAN))
    if subtitle:
        print(color("║", Ink.CYAN) + pad(color(subtitle, Ink.DIM), width - 2, "center") + color("║", Ink.CYAN))
    print(color("╚" + "═" * (width - 2) + "╝", Ink.CYAN))


def panel(title: str, lines: Iterable[str], tone: str = Ink.BLUE) -> None:
    width = term_width()
    inner = width - 4
    title_text = f" {title} "
    top_fill = max(0, width - 2 - visible_width(title_text))
    print(color("┌" + title_text + "─" * top_fill + "┐", tone))
    for line in lines:
        wrapped = wrap_line(str(line), inner) or [""]
        for segment in wrapped:
            print(color("│ ", tone) + pad(segment, inner) + color(" │", tone))
    print(color("└" + "─" * (width - 2) + "┘", tone))


def pause(message: str = "按回车键返回……") -> None:
    input(color(message, Ink.DIM))


def ask(prompt: str, valid: Optional[set[str]] = None, default: str = "") -> str:
    while True:
        answer = input(color(prompt, Ink.CYAN)).strip()
        if not answer and default:
            answer = default
        normalized = answer.lower()
        if valid is None or normalized in valid:
            return normalized
        print(color("无此选项，请重新输入。", Ink.YELLOW))


def confirm(prompt: str, default: bool = False) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    answer = ask(f"{prompt} {hint} ", {"y", "yes", "n", "no", ""})
    if not answer:
        return default
    return answer in {"y", "yes"}


def clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(value)))


def gauge(value: int, length: int = 12) -> str:
    value = clamp(value)
    filled = round(value / 100 * length)
    bar = "█" * filled + "░" * (length - filled)
    tone = Ink.GREEN if value >= 70 else Ink.YELLOW if value >= 40 else Ink.RED
    return color(f"{bar} {value:>3}", tone)


def money(amount: int) -> str:
    tone = Ink.GREEN if amount >= 3000 else Ink.YELLOW if amount >= 0 else Ink.RED
    return color(f"¥{amount:,}", tone)


class Stage(Enum):
    INTAKE = "待完成收押"
    APPEAL = "一审判后／上诉期"
    SECOND = "二审审理"
    SPC_REVIEW = "最高法死刑复核"
    RETRIAL = "发回重审"
    APPROVED = "执行命令衔接期"
    EXECUTION = "玩家执行日"
    STAYED = "暂停执行核查"
    REPRIEVED = "改判／死缓交付"
    MORTUARY = "遗体检验与收殓"
    AFTERCARE = "火化安葬与归档"
    CLOSED = "结案归档"


def parse_stage(text: str) -> Stage:
    """管理员终端同时接受枚举名、完整中文名和常用中文简称。"""
    token = text.strip()
    upper = token.upper()
    for stage in Stage:
        if upper == stage.name or token == stage.value:
            return stage
    aliases = {
        "收押": Stage.INTAKE,
        "上诉": Stage.APPEAL,
        "二审": Stage.SECOND,
        "复核": Stage.SPC_REVIEW,
        "重审": Stage.RETRIAL,
        "命令": Stage.APPROVED,
        "执行": Stage.EXECUTION,
        "暂停": Stage.STAYED,
        "死缓": Stage.REPRIEVED,
        "遗体": Stage.MORTUARY,
        "善后": Stage.AFTERCARE,
        "归档": Stage.CLOSED,
    }
    if token in aliases:
        return aliases[token]
    raise ValueError("未知阶段；可输入收押、上诉、二审、复核、重审、命令、执行、暂停、死缓、遗体、善后或归档")


INTAKE_TASK_LABELS = {
    "identity": "核验成年男性身份、羁押凭证与法律文书",
    "medical": "完成男性入所体检、伤情与男科风险筛查",
    "property": "由男警完成安全检查并清点封存随身物品",
    "clothing": "测量男性体型、配发男式衣被并封存私人衣物",
    "grooming": "完成男浴室淋浴、平头理发／胡须登记并配发洗漱包",
    "rights": "告知权利并登记律师、家属联系",
    "housing": "按男性体格、支配性与受欺凌风险分类分押",
}


EXEC_TASK_LABELS = {
    "order": "核验终审命令、红头文号与七日执行期限",
    "grounds": "排查身份错位、设备冲突与上级临时叫停信息",
    "meeting": "由玩家决定并安排最后会见／记录拒绝",
    "procurator": "召集内部监督员、书记员与执行见证人",
    "identity": "执行前验明身份、体表与健康状态",
    "letters": "登记遗言信札及个人物品，封存待处置",
}


EXECUTION_TASK_LABELS = {
    "team": "玩家接管执行权、领取命令并编成执行班",
    "site": "玩家选择执行方法、场所与自己的执行席位",
    "identity": "玩家验明正身、宣读命令并处理最后陈述",
    "handover": "玩家完成束缚、押送、就位和执行器接管",
    "execute": "玩家下令并亲自启动死刑执行",
    "death": "玩家召集法医验明死亡并封存现场记录",
}


MORTUARY_TASK_LABELS = {
    "receive": "接收遗体、双人核对身份标识并建立转运链",
    "examine": "完成法医尸表检验并审查是否需要解剖尸检",
    "autopsy": "完成尸检结论或在秘密卷内记明不作解剖检验",
    "prepare": "完成遗体清洁、更衣、覆盖、整复与入殓",
    "transfer": "由专用车辆移交殡仪馆冷藏并取得接收回执",
}


AFTER_TASK_LABELS = {
    "certificate": "汇总玩家执行记录、死亡证明、尸检／检验与接运回执",
    "letters": "审查并决定转交遗书、遗言及个人财物",
    "family": "由所方通知家属领取骨灰／遗体并保存记录",
    "permit": "核验火化许可、身份牌、死亡证明与殡仪服务清单",
    "cremation": "见证殡仪馆火化／依法免火化遗体交付并形成记录",
    "ashes": "领取、复核、封装骨灰和火化证明",
    "burial": "办理家属领取安葬或无主骨灰公益生态安放",
    "archive": "形成闭环卷宗并移交档案",
}


# 这些条目是叙事与数值标签，不包含任何现实操作参数。
COERCION_METHODS = [
    {
        "name": "轮番疲劳审讯",
        "class": "灰区施压",
        "summary": "以连续轮换问话制造疲劳，主要削弱注意与判断，伤情较少但信息容易迎合。",
        "physical": 1,
        "mental": 8,
        "submission": 7,
        "intel": 5,
        "unreliable": 7,
        "exposure": 3,
        "cost": 40,
    },
    {
        "name": "强光噪声与睡眠剥夺",
        "class": "灰区施压",
        "summary": "以环境和作息干扰削弱对象判断，心理损耗与假性配合风险较高。",
        "physical": 2,
        "mental": 11,
        "submission": 9,
        "intel": 6,
        "unreliable": 10,
        "exposure": 5,
        "cost": 60,
    },
    {
        "name": "长时间罚站、罚跪与固定姿势",
        "class": "灰区施压",
        "summary": "以强迫姿势制造体力负担，能快速压低抵抗，同时容易留下可核查伤情。",
        "physical": 5,
        "mental": 7,
        "submission": 10,
        "intel": 4,
        "unreliable": 8,
        "exposure": 7,
        "cost": 30,
    },
    {
        "name": "限食限水与生活剥夺",
        "class": "灰区施压",
        "summary": "扣减基本生活供给以换取顺从，成本很低，但健康、怨恨和台账风险累积很快。",
        "physical": 7,
        "mental": 8,
        "submission": 11,
        "intel": 5,
        "unreliable": 12,
        "exposure": 9,
        "cost": 20,
    },
    {
        "name": "羞辱、威胁与连坐恐吓",
        "class": "心理用刑",
        "summary": "利用人格羞辱和关系威胁制造恐惧，身体损耗低，但心理创伤与虚假陈述风险高。",
        "physical": 0,
        "mental": 13,
        "submission": 9,
        "intel": 7,
        "unreliable": 13,
        "exposure": 8,
        "cost": 35,
    },
    {
        "name": "报复性戒具与强迫约束",
        "class": "器械用刑",
        "summary": "把戒具从安全措施变成报复性惩罚，短期威慑强，伤情、编号和审批证据风险明显。",
        "physical": 8,
        "mental": 9,
        "submission": 12,
        "intel": 4,
        "unreliable": 12,
        "exposure": 11,
        "cost": 70,
    },
    {
        "name": "冷水刺激与水牢",
        "class": "旧式重刑",
        "summary": "以冷水和封闭水环境制造恐惧与体力损耗，属高伤情、高暴露的重刑。",
        "physical": 12,
        "mental": 13,
        "submission": 15,
        "intel": 8,
        "unreliable": 17,
        "exposure": 15,
        "cost": 110,
    },
    {
        "name": "吊架悬挂",
        "class": "旧式重刑",
        "summary": "以悬挂约束制造明显体力和关节负担，压服效果强，也容易形成无法解释的伤情。",
        "physical": 15,
        "mental": 11,
        "submission": 17,
        "intel": 7,
        "unreliable": 18,
        "exposure": 18,
        "cost": 130,
    },
    {
        "name": "鞭打与棍击",
        "class": "旧式重刑",
        "summary": "直接的殴打型重刑，短期压服高，但明显伤情、口供失真和告密风险也高。",
        "physical": 17,
        "mental": 12,
        "submission": 18,
        "intel": 7,
        "unreliable": 19,
        "exposure": 20,
        "cost": 90,
    },
    {
        "name": "老虎凳式体位折磨",
        "class": "旧式重刑",
        "summary": "以强迫体位制造持续压迫的旧式重刑，只结算伤情、崩溃与证据风险。",
        "physical": 19,
        "mental": 15,
        "submission": 20,
        "intel": 9,
        "unreliable": 22,
        "exposure": 23,
        "cost": 170,
    },
    {
        "name": "辣椒水式刺激",
        "class": "刺激性重刑",
        "summary": "以刺激性物质制造急性痛苦和恐惧，心理损耗、失真口供和医疗证据风险很高。",
        "physical": 14,
        "mental": 17,
        "submission": 19,
        "intel": 8,
        "unreliable": 23,
        "exposure": 21,
        "cost": 120,
    },
    {
        "name": "夹指与指端刑",
        "class": "旧式重刑",
        "summary": "针对手部的旧式重刑，压服高但伤情难以掩盖，所得陈述的可信度会快速下降。",
        "physical": 18,
        "mental": 16,
        "submission": 21,
        "intel": 8,
        "unreliable": 24,
        "exposure": 24,
        "cost": 150,
    },
    {
        "name": "烙烫",
        "class": "秘密重刑",
        "summary": "以热损伤制造剧烈恐惧的秘密重刑，伤情、治疗、死亡与调查风险都极高。",
        "physical": 21,
        "mental": 18,
        "submission": 22,
        "intel": 8,
        "unreliable": 27,
        "exposure": 28,
        "cost": 190,
    },
    {
        "name": "电击",
        "class": "秘密重刑",
        "summary": "以电刺激制造痛苦与失控恐惧的秘密重刑，短期压服强，医疗与死亡风险极高。",
        "physical": 23,
        "mental": 19,
        "submission": 24,
        "intel": 10,
        "unreliable": 29,
        "exposure": 31,
        "cost": 230,
    },
    {
        "name": "模拟处决与死亡威胁",
        "class": "心理重刑",
        "summary": "制造即将死亡的假象以击穿心理防线，身体损耗较低，崩溃与虚假迎合风险极高。",
        "physical": 3,
        "mental": 24,
        "submission": 23,
        "intel": 11,
        "unreliable": 30,
        "exposure": 26,
        "cost": 180,
    },
    {
        "name": "超负荷体能操与负重惩戒",
        "class": "男子体能用刑",
        "summary": "以超过个体承受能力的体能负担作为惩罚，对体格较弱或有旧病者风险更高。",
        "physical": 13,
        "mental": 9,
        "submission": 16,
        "intel": 4,
        "unreliable": 17,
        "exposure": 16,
        "cost": 100,
    },
    {
        "name": "强制剃发与男性尊严羞辱",
        "class": "男子羞辱用刑",
        "summary": "以强制改变仪容和公开羞辱打击自尊，身体损耗低，怨恨、依附扭曲与申诉风险高。",
        "physical": 1,
        "mental": 17,
        "submission": 13,
        "intel": 4,
        "unreliable": 18,
        "exposure": 17,
        "cost": 70,
        "grooming_abuse": True,
    },
    {
        "name": "剥夺洗浴、剃须与男用卫生用品",
        "class": "男子生活剥夺",
        "summary": "以剥夺清洁、理容与基本卫生用品作为惩罚，成本低但会持续累积健康和怨恨。",
        "physical": 4,
        "mental": 13,
        "submission": 14,
        "intel": 3,
        "unreliable": 18,
        "exposure": 18,
        "cost": 35,
        "hygiene_abuse": True,
    },
]


@dataclass
class Detainee:
    uid: str
    name: str
    sex: str
    age: int
    hometown: str
    charge: str
    stage: Stage = Stage.INTAKE
    days_held: int = 0
    days_in_stage: int = 0
    event_due: int = 0
    health: int = 78
    mental: int = 62
    risk: int = 55
    rights: int = 45
    record: int = 45
    cell: str = "待分押"
    family_status: str = "待核实"
    lawyer_status: str = "待安排"
    petitions: int = 0
    case_attention: int = 0
    review_questioned: bool = False
    special_note: str = "无"
    outcome: str = ""
    height_cm: int = 172
    weight_kg: int = 68
    chest_cm: int = 92
    waist_cm: int = 82
    shoe_size: int = 42
    male_build: str = "标准体格"
    dominance: int = 50
    vulnerability: int = 50
    clothing_size: str = "M"
    uniform_sets: int = 0
    underwear_sets: int = 0
    shoes_issued: bool = False
    bedding_issued: bool = False
    winter_coat_issued: bool = False
    clothing_condition: int = 100
    laundry_age: int = 0
    personal_clothing_status: str = "待清点"
    clothing_log: list[str] = field(default_factory=list)
    body_search_status: str = "待在男子收押搜身室办理"
    hygiene_kit_issued: bool = False
    # 新收押人员尚未形成“距上次”周期，不应显示 99 日逾期。
    bath_age: int = 0
    shave_age: int = 0
    haircut_age: int = 0
    grooming_status: str = "待办理"
    male_health_status: str = "待完成男性专项筛查"
    restraint_type: str = "无"
    restraint_size: str = "标准号"
    restraint_reason: str = ""
    restraint_days: int = 0
    restraint_review_due: int = 0
    restraint_skin: int = 100
    restraint_approved: bool = False
    restraint_log: list[str] = field(default_factory=list)
    outdoor_today: bool = False
    outdoor_missed: int = 0
    outdoor_sessions: int = 0
    labor_prohibition_recorded: bool = False
    interrogation_status: str = "无待办提讯"
    interrogation_agency: str = ""
    interrogation_document_valid: Optional[bool] = None
    interrogation_step: int = 0
    interrogations: int = 0
    post_interrogation_exam: bool = False
    mistreatment_complaint: bool = False
    conduct: int = 72
    obedience: int = 52
    fear: int = 18
    trust: int = 42
    resentment: int = 12
    dependence: int = 8
    desire_pressure: int = 28
    temperament: str = "谨慎"
    speech_style: str = "先观察再回答"
    current_emotion: str = "戒备"
    memories: list[str] = field(default_factory=list)
    last_words: str = "请把我的个人物品和最后一封信按登记处理。"
    violation_pending: str = ""
    violation_severity: int = 0
    violation_evidence: int = 0
    discipline_reviewed: bool = False
    discipline_status: str = "无处分"
    confinement_days: int = 0
    discipline_log: list[str] = field(default_factory=list)
    force_incident: str = ""
    force_level: int = 0
    force_outcome: str = ""
    force_medical_done: bool = False
    resistance: int = 72
    trauma: int = 0
    coerced_intelligence: int = 0
    confession_reliability: int = 88
    coercion_sessions: int = 0
    last_coercion: str = "无"
    coercion_history: list[str] = field(default_factory=list)
    execution_method: str = "待玩家选择"
    execution_site: str = "待玩家选择"
    execution_operator: str = "待指定"
    execution_fault: str = "无"
    execution_attempts: int = 0
    execution_started: bool = False
    executed: bool = False
    death_verified: bool = False
    execution_tasks: dict[str, bool] = field(
        default_factory=lambda: {key: False for key in EXECUTION_TASK_LABELS}
    )
    autopsy_trigger: str = "待审查"
    autopsy_result: str = "待办理"
    body_location: str = "无"
    mortuary_tasks: dict[str, bool] = field(
        default_factory=lambda: {key: False for key in MORTUARY_TASK_LABELS}
    )
    intake_tasks: dict[str, bool] = field(
        default_factory=lambda: {key: False for key in INTAKE_TASK_LABELS}
    )
    exec_tasks: dict[str, bool] = field(
        default_factory=lambda: {key: False for key in EXEC_TASK_LABELS}
    )
    after_tasks: dict[str, bool] = field(
        default_factory=lambda: {key: False for key in AFTER_TASK_LABELS}
    )
    family_claims: Optional[bool] = None
    remains_form: str = "待定"
    burial_result: str = "待定"
    intake_workflow: dict = field(default_factory=dict)
    history: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["stage"] = self.stage.name
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Detainee":
        values = dict(data)
        values["sex"] = "男"
        legacy_name_map = {
            "静华": "敬华",
            "晓燕": "晓岩",
            "丽萍": "立平",
            "慧敏": "惠民",
            "若兰": "若岚",
            "雪晴": "学庆",
        }
        for old_given, male_given in legacy_name_map.items():
            if str(values.get("name", "")).endswith(old_given):
                values["name"] = str(values["name"])[:-len(old_given)] + male_given
                break
        cell = str(values.get("cell", "待分押"))
        values["cell"] = cell.replace("女监区", "男子重刑监区").replace("男监区", "男子重刑监区")
        values["stage"] = Stage[values["stage"]]
        saved_intake = values.get("intake_tasks", {})
        saved_exec = values.get("exec_tasks", {})
        saved_execution = values.get("execution_tasks", {})
        saved_mortuary = values.get("mortuary_tasks", {})
        saved_after = values.get("after_tasks", {})
        values["intake_tasks"] = {key: bool(saved_intake.get(key, False)) for key in INTAKE_TASK_LABELS}
        values["exec_tasks"] = {key: bool(saved_exec.get(key, False)) for key in EXEC_TASK_LABELS}
        values["execution_tasks"] = {
            key: bool(saved_execution.get(key, False)) for key in EXECUTION_TASK_LABELS
        }
        values["mortuary_tasks"] = {
            key: bool(saved_mortuary.get(key, False)) for key in MORTUARY_TASK_LABELS
        }
        values["after_tasks"] = {key: bool(saved_after.get(key, False)) for key in AFTER_TASK_LABELS}
        male_defaults = {
            "height_cm": 172,
            "weight_kg": 68,
            "chest_cm": 92,
            "waist_cm": 82,
            "shoe_size": 42,
            "male_build": "标准体格",
            "dominance": 50,
            "vulnerability": 50,
            "body_search_status": "男子收押搜身室安全检查已完成",
            "hygiene_kit_issued": values["stage"] is not Stage.INTAKE,
            "bath_age": 1 if values["stage"] is not Stage.INTAKE else 0,
            "shave_age": 1 if values["stage"] is not Stage.INTAKE else 0,
            "haircut_age": 7 if values["stage"] is not Stage.INTAKE else 0,
            "grooming_status": "男浴室淋浴、理发剃须与洗漱包配发已登记" if values["stage"] is not Stage.INTAKE else "待办理",
            "male_health_status": "男性专项筛查未见紧急异常",
            "restraint_size": "标准号",
        }
        for key, default in male_defaults.items():
            values.setdefault(key, default)
        if values["stage"] is not Stage.INTAKE and "clothing_size" not in values:
            values.update(
                clothing_size="M",
                uniform_sets=2,
                underwear_sets=2,
                shoes_issued=True,
                bedding_issued=True,
                personal_clothing_status="私人衣物已封存",
            )
            values["intake_tasks"]["clothing"] = True
        if values["stage"] is not Stage.INTAKE:
            values["intake_tasks"]["grooming"] = True
        values["history"] = [
            str(item).replace("女监区", "男子重刑监区").replace("男女监区", "男子监区")
            for item in values.get("history", [])
        ]
        return cls(**values)

    @property
    def active(self) -> bool:
        return self.stage is not Stage.CLOSED

    @property
    def in_custody(self) -> bool:
        return self.stage not in {Stage.MORTUARY, Stage.AFTERCARE, Stage.CLOSED}

    @property
    def intake_complete(self) -> bool:
        return all(self.intake_tasks.values())

    @property
    def execution_ready(self) -> bool:
        return all(self.exec_tasks.values())

    @property
    def execution_day_ready(self) -> bool:
        return all(self.execution_tasks.values())

    @property
    def mortuary_ready(self) -> bool:
        return all(self.mortuary_tasks.values())

    @property
    def aftercare_ready(self) -> bool:
        return all(self.after_tasks[key] for key in AFTER_TASK_LABELS if key != "archive")


DIFFICULTIES = {
    "1": {
        "name": "新任所长",
        "funds": 18000,
        "capacity": 14,
        "actions": 4,
        "pressure": 0.80,
    },
    "2": {
        "name": "常态值守",
        "funds": 12000,
        "capacity": 12,
        "actions": 3,
        "pressure": 1.00,
    },
    "3": {
        "name": "专项督察",
        "funds": 8000,
        "capacity": 10,
        "actions": 3,
        "pressure": 1.25,
    },
}

CONTACT_ROLE_TEMPLATES = {
    "supplier": {
        "title": "监管物资供应商经理",
        "speech": "先谈交期，再谈价格，最后才问要不要留痕。",
        "names": ["王广利", "周建成", "韩德生", "吕国梁"],
        "greed": (62, 82),
        "caution": (38, 66),
    },
    "family": {
        "title": "家属手续联络人",
        "speech": "总说家里等不起，也会记住每一句承诺。",
        "names": ["陈玉梅", "赵丽华", "孙桂兰", "何美琴"],
        "greed": (34, 64),
        "caution": (48, 78),
    },
    "staff": {
        "title": "监管中队副队长",
        "speech": "说话谨慎，总把最重要的半句留在门外。",
        "names": ["秦志强", "许卫东", "蒋建军", "冯绍辉"],
        "greed": (42, 72),
        "caution": (54, 82),
    },
    "superior": {
        "title": "监管支队副支队长",
        "speech": "只谈大局、口径和谁应该承担责任。",
        "names": ["张宏伟", "孔振华", "沈国庆", "褚健民"],
        "greed": (36, 66),
        "caution": (68, 90),
    },
    "lawyer": {
        "title": "律师事务联络人",
        "speech": "习惯先问材料在哪里，再问谁签过字。",
        "names": ["郑文涛", "吴明宇", "钱志远", "卫晓川"],
        "greed": (38, 68),
        "caution": (58, 86),
    },
    "mortuary": {
        "title": "殡葬项目承办经理",
        "speech": "把接运、封签和人情都换算成结算单。",
        "names": ["李成林", "朱海峰", "施世杰", "杨凯峰"],
        "greed": (58, 84),
        "caution": (46, 76),
    },
}


def build_default_contacts(seed: int) -> list[ContactRecord]:
    """使用独立随机源生成关系人，不改变原游戏的人物随机序列。"""
    generator = random.Random(int(seed) ^ 0x5A17D33)
    contacts: list[ContactRecord] = []
    for index, (role, template) in enumerate(CONTACT_ROLE_TEMPLATES.items(), 1):
        contacts.append(
            ContactRecord(
                cid=f"REL-{index:02d}",
                role=role,
                name=generator.choice(template["names"]),
                title=template["title"],
                speech_style=template["speech"],
                relationship=generator.randint(38, 58),
                greed=generator.randint(*template["greed"]),
                caution=generator.randint(*template["caution"]),
            )
        )
    return contacts


def merge_contacts(saved: Iterable[ContactRecord], seed: int) -> list[ContactRecord]:
    current = list(saved)
    roles = {item.role for item in current}
    for contact in build_default_contacts(seed):
        if contact.role not in roles:
            current.append(contact)
            roles.add(contact.role)
    return current


def default_dark_practices() -> dict[str, DarkPractice]:
    return {
        key: DarkPractice(practice_id=key, label=label)
        for key, label in DARK_PRACTICE_LABELS.items()
    }


@dataclass
class GameState:
    facility_name: str
    warden_name: str
    difficulty: str
    seed: int
    rng_counter: int = 0
    day: int = 1
    funds: int = 12000
    capacity: int = 12
    action_points: int = 3
    max_actions: int = 3
    mode: str = "标准值班"
    clock_minutes: int = 8 * 60
    shift_end_minutes: int = 22 * 60
    time_frozen: bool = False
    cheats_used: bool = False
    no_forced_game_over: bool = False
    unlimited_resources: bool = False
    adult_event_level: int = 1
    deterrence: int = 52
    institutional_trust: int = 48
    procedure: int = 70
    darkness: int = 0
    political_capital: int = 45
    organizational_cover: int = 30
    evidence_pressure: int = 0
    blackmail_pressure: int = 0
    investigation_stage: int = 0
    investigation_reason: str = ""
    investigation_days: int = 0
    investigation_scene_stage: int = 0
    secrets: list[str] = field(default_factory=list)
    pending_tasks: list[str] = field(default_factory=list)
    compliance: int = 76
    safety: int = 74
    care: int = 72
    records: int = 70
    morale: int = 68
    food_stock: int = 80
    medicine_stock: int = 45
    clothing_stock: dict[str, int] = field(
        default_factory=lambda: dict(MALE_CLOTHING_DEFAULTS)
    )
    hygiene_stock: dict[str, int] = field(
        default_factory=lambda: dict(MALE_HYGIENE_DEFAULTS)
    )
    restraint_stock: dict[str, int] = field(
        default_factory=lambda: dict(MALE_RESTRAINT_DEFAULTS)
    )
    mortuary_stock: dict[str, int] = field(
        default_factory=lambda: {"遗体袋": 8, "身份封签": 16, "男式殓衣": 8, "骨灰盒": 8, "防护包": 12}
    )
    male_facilities: dict[str, int] = field(
        default_factory=lambda: dict(MALE_FACILITY_DEFAULTS)
    )
    facility_condition: int = 72
    yard_condition: int = 76
    staff_available: int = 82
    labor_pool: int = 6
    labor_tools: int = 72
    labor_safety: int = 76
    labor_fund: int = 0
    labor_reviewed_today: bool = False
    labor_shift_today: bool = False
    labor_order: dict = field(default_factory=dict)
    labor_orders_completed: int = 0
    daily_plan_rules: dict[str, int | bool] = field(
        default_factory=lambda: dict(DEFAULT_DAILY_PLAN_RULES)
    )
    daily_plans: list[DailyPlanItem] = field(default_factory=list)
    daily_plan_generated_day: int = 0
    daily_plan_serial: int = 0
    secret_funds: int = 0
    corruption_heat: int = 0
    staff_loyalty: int = 48
    staff_knowledge: int = 0
    contacts: list[ContactRecord] = field(default_factory=list)
    dark_practices: dict[str, DarkPractice] = field(default_factory=default_dark_practices)
    ledger_entries: list[LedgerEntry] = field(default_factory=list)
    work_orders: list[WorkOrder] = field(default_factory=list)
    ledger_serial: int = 0
    order_serial: int = 0
    serial: int = 0
    closed_cases: int = 0
    prison_transfers: int = 0
    executions_coordinated: int = 0
    stays_reported: int = 0
    interrogations_completed: int = 0
    restraint_uses: int = 0
    outdoor_sessions: int = 0
    labor_shifts: int = 0
    disciplinary_actions: int = 0
    force_incidents_resolved: int = 0
    coercion_sessions: int = 0
    coercion_deaths: int = 0
    coerced_intelligence: int = 0
    exposure: int = 0
    secrecy: int = 76
    player_executions: int = 0
    autopsies_completed: int = 0
    cremations_completed: int = 0
    burials_completed: int = 0
    major_incidents: int = 0
    inspections: int = 0
    term_report_seen: bool = False
    game_over_reason: str = ""
    detainees: list[Detainee] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["detainees"] = [d.to_dict() for d in self.detainees]
        data["version"] = VERSION
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "GameState":
        values = dict(data)
        values.pop("version", None)
        values["detainees"] = [Detainee.from_dict(item) for item in values.get("detainees", [])]
        seed = int(values.get("seed", 0))
        saved_contacts = [
            item if isinstance(item, ContactRecord) else ContactRecord.from_dict(item)
            for item in values.get("contacts", [])
        ]
        values["contacts"] = merge_contacts(saved_contacts, seed)
        practices = default_dark_practices()
        for key, item in values.get("dark_practices", {}).items():
            restored = item if isinstance(item, DarkPractice) else DarkPractice.from_dict(item)
            practices[str(key)] = restored
        values["dark_practices"] = practices
        values["ledger_entries"] = [
            item if isinstance(item, LedgerEntry) else LedgerEntry.from_dict(item)
            for item in values.get("ledger_entries", [])
        ]
        saved_orders = [
            item if isinstance(item, WorkOrder) else WorkOrder.from_dict(item)
            for item in values.get("work_orders", [])
        ]
        if not saved_orders:
            for index, task in enumerate(values.get("pending_tasks", []), 1):
                saved_orders.append(
                    WorkOrder(
                        order_id=f"LEGACY-{index:04d}",
                        kind="旧待办",
                        source="v3.3.0 字符串待办",
                        priority="普通",
                        due_day=int(values.get("day", 1)),
                        stage="待办理",
                        status="未结",
                        legacy_text=str(task),
                        history=[str(task)],
                    )
                )
        values["work_orders"] = saved_orders
        plan_rules = dict(DEFAULT_DAILY_PLAN_RULES)
        plan_rules.update(values.get("daily_plan_rules", {}))
        values["daily_plan_rules"] = plan_rules
        values["daily_plans"] = [
            item if isinstance(item, DailyPlanItem) else DailyPlanItem.from_dict(item)
            for item in values.get("daily_plans", [])
        ]
        values["daily_plan_serial"] = max(
            int(values.get("daily_plan_serial", 0)),
            len(values["daily_plans"]),
        )
        values["ledger_serial"] = max(
            int(values.get("ledger_serial", 0)),
            len(values["ledger_entries"]),
        )
        values["order_serial"] = max(
            int(values.get("order_serial", 0)),
            len(values["work_orders"]),
        )
        saved_clothing = values.get("clothing_stock", {})
        clothing = dict(MALE_CLOTHING_DEFAULTS)
        legacy_clothing = {
            "所服": "男式所服",
            "内衣": "平角内裤",
            "鞋": "男式布鞋",
            "被褥": "被褥",
            "冬衣": "男式冬衣",
        }
        for old_name, new_name in legacy_clothing.items():
            if old_name in saved_clothing:
                clothing[new_name] = int(saved_clothing[old_name])
        for name in MALE_CLOTHING_DEFAULTS:
            if name in saved_clothing:
                clothing[name] = int(saved_clothing[name])
        values["clothing_stock"] = clothing
        hygiene = dict(MALE_HYGIENE_DEFAULTS)
        hygiene.update({key: int(value) for key, value in values.get("hygiene_stock", {}).items() if key in hygiene})
        values["hygiene_stock"] = hygiene
        saved_restraints = values.get("restraint_stock", {})
        restraints = dict(MALE_RESTRAINT_DEFAULTS)
        for name in MALE_RESTRAINT_DEFAULTS:
            if name in saved_restraints:
                restraints[name] = int(saved_restraints[name])
        if "手铐" in saved_restraints:
            restraints["标准号手铐"] = max(0, int(saved_restraints["手铐"]) * 2 // 3)
            restraints["加大号手铐"] = max(0, int(saved_restraints["手铐"]) - restraints["标准号手铐"])
        if "脚镣" in saved_restraints:
            restraints["标准号脚镣"] = max(0, int(saved_restraints["脚镣"]) * 2 // 3)
            restraints["加大号脚镣"] = max(0, int(saved_restraints["脚镣"]) - restraints["标准号脚镣"])
        if "警绳" in saved_restraints:
            restraints["警绳"] = int(saved_restraints["警绳"])
        values["restraint_stock"] = restraints
        mortuary = {"遗体袋": 8, "身份封签": 16, "男式殓衣": 8, "骨灰盒": 8, "防护包": 12}
        mortuary.update(values.get("mortuary_stock", {}))
        values["mortuary_stock"] = mortuary
        facilities = dict(MALE_FACILITY_DEFAULTS)
        facilities.update({key: clamp(value) for key, value in values.get("male_facilities", {}).items() if key in facilities})
        values["male_facilities"] = facilities
        values["logs"] = [
            str(item).replace("女监区", "男子重刑监区").replace("男女监区", "男子监区")
            for item in values.get("logs", [])
        ]
        return cls(**values)

    @property
    def setting(self) -> dict:
        return next(value for value in DIFFICULTIES.values() if value["name"] == self.difficulty)

    @property
    def today(self) -> date:
        return START_DATE + timedelta(days=self.day - 1)

    @property
    def active_detainees(self) -> list[Detainee]:
        return [d for d in self.detainees if d.active]

    @property
    def in_custody_detainees(self) -> list[Detainee]:
        return [d for d in self.detainees if d.in_custody]

    def rng(self) -> random.Random:
        generator = random.Random(self.seed + self.rng_counter * 104729)
        self.rng_counter += 1
        return generator

    def choice(self, values: list):
        return self.rng().choice(values)

    def randint(self, low: int, high: int) -> int:
        return self.rng().randint(low, high)

    def chance(self, probability: float) -> bool:
        return self.rng().random() < probability

    def add_log(self, message: str) -> None:
        stamp = self.today.strftime("%m-%d")
        self.logs.append(f"{stamp}  {message}")
        self.logs = self.logs[-160:]


SURNAMES = [
    "赵", "钱", "孙", "李", "周", "吴", "郑", "王", "冯", "陈", "褚", "卫",
    "蒋", "沈", "韩", "杨", "朱", "秦", "许", "何", "吕", "施", "张", "孔",
]
GIVEN_NAMES = [
    "建明", "海峰", "志远", "文涛", "晓川", "国梁", "成林", "伟民", "俊杰",
    "明宇", "启航", "德生", "志强", "建军", "振华", "卫东", "国庆", "永刚",
    "志豪", "世杰", "正阳", "凯峰", "旭东", "健民", "鹏飞", "绍辉", "宏伟",
]
HOMETOWNS = [
    "临江北城区", "临江南湖区", "清源县", "新港市", "安河县", "东岚市",
    "怀川市", "江宁省平州县", "河西省望山市", "南岭省榕城市",
]
CHARGES = [
    "故意杀人罪", "抢劫罪", "绑架罪", "以危险方法危害公共安全罪",
    "走私、贩卖、运输、制造毒品罪",
]


def stage_wait(state: GameState, stage: Stage) -> int:
    pressure = state.setting["pressure"]
    ranges = {
        Stage.APPEAL: (5, 10),
        Stage.SECOND: (10, 20),
        Stage.SPC_REVIEW: (16, 34),
        Stage.RETRIAL: (14, 28),
        Stage.STAYED: (8, 18),
        Stage.REPRIEVED: (4, 8),
    }
    low, high = ranges.get(stage, (5, 10))
    return max(2, round(state.randint(low, high) / pressure))


def make_detainee(state: GameState, stage: Stage = Stage.INTAKE) -> Detainee:
    state.serial += 1
    name = state.choice(SURNAMES) + state.choice(GIVEN_NAMES)
    while any(item.name == name for item in state.detainees):
        name = state.choice(SURNAMES) + state.choice(GIVEN_NAMES)
    male_build = state.choice(["瘦削", "标准体格", "标准体格", "结实", "魁梧"])
    height_cm = state.randint(158, 193)
    build_weight = {"瘦削": -9, "标准体格": 0, "结实": 8, "魁梧": 17}[male_build]
    weight_kg = clamp(height_cm - 105 + build_weight + state.randint(-4, 5), 48, 118)
    chest_cm = clamp(84 + (height_cm - 165) // 3 + build_weight // 2 + state.randint(-3, 4), 80, 126)
    waist_cm = clamp(74 + (weight_kg - 58) // 2 + state.randint(-3, 4), 68, 118)
    shoe_size = clamp(39 + (height_cm - 160) // 7 + state.randint(-1, 1), 38, 47)
    clothing_size = "S" if chest_cm < 88 else "M" if chest_cm < 96 else "L" if chest_cm < 104 else "XL" if chest_cm < 114 else "2XL"
    restraint_size = "加大号" if male_build == "魁梧" or weight_kg >= 88 else "标准号"
    temperament = state.choice(TEMPERAMENTS)
    person = Detainee(
        uid=f"LJ-{START_DATE.year}-{state.serial:04d}",
        name=name,
        sex="男",
        age=state.randint(22, 67),
        hometown=state.choice(HOMETOWNS),
        charge=state.choice(CHARGES),
        stage=stage,
        health=state.randint(58, 92),
        mental=state.randint(40, 78),
        risk=state.randint(42, 82),
        height_cm=height_cm,
        weight_kg=weight_kg,
        chest_cm=chest_cm,
        waist_cm=waist_cm,
        shoe_size=shoe_size,
        male_build=male_build,
        dominance=state.randint(34, 88),
        vulnerability=state.randint(25, 82),
        clothing_size=clothing_size,
        restraint_size=restraint_size,
        temperament=temperament,
        speech_style=SPEECH_STYLES[temperament],
        current_emotion=state.choice(["戒备", "焦虑", "压抑", "愤怒", "茫然"]),
        last_words=state.choice(LAST_WORDS_POOL),
        conduct=state.randint(58, 88),
        family_status=state.choice(["已取得联系", "号码待核", "亲属在外地", "无有效联系人"]),
        lawyer_status=state.choice(["有委托辩护人", "法律援助已指派", "待安排"]),
        special_note=state.choice([
            "无", "高血压史", "糖尿病史", "失眠", "宗教饮食需求",
            "慢性前列腺炎史", "腹股沟疝史", "排尿症状待复查",
        ]),
        male_health_status=(
            "待完成男性专项筛查"
            if stage is Stage.INTAKE else
            state.choice([
                "男性专项筛查未见紧急异常",
                "泌尿系统症状待门诊复查",
                "前列腺与排尿情况需随访",
                "腹股沟疝风险需限制负重",
            ])
        ),
        resistance=state.randint(52, 92),
        confession_reliability=state.randint(76, 96),
    )
    if stage is not Stage.INTAKE:
        person.intake_tasks = {key: True for key in INTAKE_TASK_LABELS}
        wing = "A" if person.vulnerability >= 65 else "C" if person.dominance >= 70 else "B"
        person.cell = f"男子重刑监区-{wing}{state.randint(1, 4):02d}室"
        person.uniform_sets = 2
        person.underwear_sets = 2
        person.shoes_issued = True
        person.bedding_issued = True
        person.winter_coat_issued = state.today.month in {11, 12, 1, 2, 3}
        person.clothing_condition = state.randint(72, 96)
        person.laundry_age = state.randint(0, 4)
        person.hygiene_kit_issued = True
        person.bath_age = state.randint(0, 3)
        person.shave_age = state.randint(0, 5)
        person.haircut_age = state.randint(3, 24)
        person.body_search_status = "由男警在男子收押搜身室完成安全检查并记录体表特征"
        person.grooming_status = "男浴室淋浴、平头理发／胡须状态和男用洗漱包均已登记"
        person.personal_clothing_status = "私人衣物清点封存，三联单附卷"
        person.rights = state.randint(58, 82)
        person.record = state.randint(58, 84)
        person.days_held = state.randint(10, 80)
        person.event_due = stage_wait(state, stage)
    person.history.append(f"{state.today.isoformat()} 以成年男性身份收到虚构案卷，当前节点：{stage.value}")
    return person


def initial_state(
    facility: str,
    warden: str,
    difficulty_key: str,
    mode: str = "标准值班",
) -> GameState:
    setting = DIFFICULTIES[difficulty_key]
    configured_seed = os.getenv("DEATH_ROW_WARDEN_SEED", "").strip()
    seed = int(configured_seed) if configured_seed else random.SystemRandom().randint(100000, 999999999)
    state = GameState(
        facility_name=facility,
        warden_name=warden,
        difficulty=setting["name"],
        seed=seed,
        funds=setting["funds"],
        capacity=setting["capacity"],
        action_points=setting["actions"],
        max_actions=setting["actions"],
        mode=mode,
    )
    state.contacts = build_default_contacts(seed)
    if mode == "创造模式":
        state.funds = 999_999
        state.unlimited_resources = True
        state.time_frozen = True
        state.no_forced_game_over = True
        state.staff_available = 100
        state.morale = 100
        for stock in (state.clothing_stock, state.hygiene_stock, state.restraint_stock, state.mortuary_stock):
            for key in stock:
                stock[key] = 999
        state.food_stock = 9999
        state.medicine_stock = 9999
    elif mode == "自定义沙盘":
        state.funds += 20_000
        state.no_forced_game_over = True
        state.organizational_cover = 55
    for stage in [Stage.INTAKE, Stage.APPEAL, Stage.SECOND, Stage.SPC_REVIEW]:
        state.detainees.append(make_detainee(state, stage))
    sample = state.detainees[2]
    sample.violation_pending = "故意损坏监室公用水杯并与同监室人员争执"
    sample.violation_severity = 2
    sample.violation_evidence = 68
    sample.discipline_status = "违纪事实待调查"
    state.add_log(f"{warden}就任{facility}值班负责人。")
    state.add_log(f"本档案运行模式：{mode}。v3.2 使用值班时钟，不再使用行动点。")
    state.add_log("本所仅收押成年男性；男子监区、男浴室、男科诊室、男子禁闭室与身后事务链全部划归玩家调度。")
    state.add_log(f"{sample.name}有一宗监规违纪待调查，必须先听取陈述再决定处分。")
    ensure_daily_plan_draft(state)
    return state


def save_candidates() -> list[Path]:
    explicit = os.getenv("DEATH_ROW_WARDEN_SAVE")
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    try:
        candidates.append(Path(__file__).resolve().with_name(SAVE_FILENAME))
    except NameError:
        pass
    candidates.append(Path.home() / SAVE_FILENAME)
    unique: list[Path] = []
    for item in candidates:
        if item not in unique:
            unique.append(item)
    return unique


def legacy_save_candidates() -> list[Path]:
    """v3.2 默认存档位置；只用于首次迁移，绝不原地改写。"""
    candidates: list[Path] = []
    try:
        candidates.append(Path(__file__).resolve().with_name(LEGACY_SAVE_FILENAME))
    except NameError:
        pass
    candidates.append(Path.home() / LEGACY_SAVE_FILENAME)
    unique: list[Path] = []
    for item in candidates:
        if item not in unique:
            unique.append(item)
    return unique


def save_game(state: GameState, quiet: bool = False) -> Optional[Path]:
    payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2)
    last_error: Optional[Exception] = None
    for destination in save_candidates():
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(payload, encoding="utf-8")
            os.replace(temporary, destination)
            if not quiet:
                print(color(f"存档完成：{destination}", Ink.GREEN))
            return destination
        except OSError as exc:
            last_error = exc
    if not quiet:
        print(color(f"存档失败：{last_error}", Ink.RED))
    return None


def find_save() -> Optional[Path]:
    return next((path for path in save_candidates() if path.exists()), None)


def migrate_legacy_save(source: Path) -> Optional[GameState]:
    """将 v3.2 存档复制为新存档，同时留存时间戳原始备份。"""
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = source.with_name(f"{source.stem}.v3.2-backup-{timestamp}{source.suffix}")
    destination = source.with_name(SAVE_FILENAME)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    try:
        raw = source.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        state = GameState.from_dict(data)
        ensure_daily_plan_draft(state)
        state.add_log(f"v3.2 存档已以备份副本迁移至 {VERSION_LABEL}。")
        backup.write_bytes(raw)
        payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2)
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, destination)
        return state
    except (OSError, ValueError, KeyError, TypeError):
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        return None


def migrate_versioned_save(source: Path, data: dict) -> Optional[GameState]:
    """在原 v3.3 文件旁先留备份，再原子写入当前小版本。"""
    saved_version = str(data.get("version", "3.3.0"))
    if saved_version == VERSION:
        state = GameState.from_dict(data)
        ensure_daily_plan_draft(state)
        return state
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    safe_version = re.sub(r"[^0-9A-Za-z._-]+", "_", saved_version) or "unknown"
    backup = source.with_name(f"{source.stem}.v{safe_version}-backup-{timestamp}{source.suffix}")
    temporary = source.with_suffix(source.suffix + ".tmp")
    try:
        raw = source.read_bytes()
        state = GameState.from_dict(data)
        ensure_daily_plan_draft(state)
        state.add_log(f"v{saved_version} 存档已备份并迁移至 {VERSION_LABEL}。")
        backup.write_bytes(raw)
        temporary.write_text(
            json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, source)
        return state
    except (OSError, ValueError, KeyError, TypeError):
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        return None


def load_game() -> Optional[GameState]:
    source = find_save()
    if source is not None:
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            return migrate_versioned_save(source, data)
        except (OSError, ValueError, KeyError, TypeError):
            return None
    legacy = next((path for path in legacy_save_candidates() if path.exists()), None)
    if legacy is None:
        return None
    return migrate_legacy_save(legacy)


def spend(state: GameState, amount: int, purpose: str) -> bool:
    if state.unlimited_resources:
        state.add_log(f"创造模式资源调用：{purpose}（预算限制已关闭）")
        return True
    if state.funds < amount:
        print(color(f"经费不足：{purpose}需要 ¥{amount:,}。", Ink.RED))
        return False
    state.funds -= amount
    return True


def clock_label(state: GameState) -> str:
    hour, minute = divmod(max(0, state.clock_minutes), 60)
    return f"{hour:02d}:{minute:02d}"


def advance_time(state: GameState, minutes: int, label: str) -> bool:
    """推进值班时间；查看资料和界面导航不耗时。"""
    minutes = max(0, int(minutes))
    if state.time_frozen:
        state.add_log(f"{label}（时间冻结）")
        return True
    target = state.clock_minutes + minutes
    if target > 24 * 60:
        panel(
            "无法排入今日",
            [
                f"当前 {clock_label(state)}，该业务预计需要 {minutes} 分钟。",
                "请结束今日值班，或先处理能够在午夜前完成的事项。",
            ],
            Ink.YELLOW,
        )
        pause()
        return False
    play_progress(label, minutes)
    overtime = max(0, target - state.shift_end_minutes)
    state.clock_minutes = target
    if overtime:
        change_metric(state, "staff_available", -max(1, overtime // 90))
        change_metric(state, "morale", -max(1, overtime // 120))
    state.add_log(f"{label}；值班时间推进至 {clock_label(state)}")
    return True


def use_action(state: GameState, label: str, cost: int = 1) -> bool:
    # v3.2：旧业务仍调用 use_action，但 cost 已解释为工作量，不再扣行动点。
    return advance_time(state, max(20, 35 * max(1, cost)), label)


def apply_person_feedback(
    person: Detainee,
    *,
    obedience: int = 0,
    fear: int = 0,
    trust: int = 0,
    resentment: int = 0,
    dependence: int = 0,
) -> None:
    for key, amount in {
        "obedience": obedience,
        "fear": fear,
        "trust": trust,
        "resentment": resentment,
        "dependence": dependence,
    }.items():
        setattr(person, key, clamp(getattr(person, key) + amount))


def feedback_lines(person: Detainee, messages: Iterable[str]) -> list[str]:
    return [
        *messages,
        (
            f"人员反馈：服从{person.obedience}  恐惧{person.fear}  "
            f"信任{person.trust}  怨恨{person.resentment}  依赖{person.dependence}"
        ),
    ]


def play_progress(label: str, minutes: int = 35) -> None:
    """为有效业务提供可跳过的短演出；重定向和自动测试不等待。"""
    if not sys.stdout.isatty() or os.getenv("NO_ANIMATION"):
        return
    total = 12
    seconds = min(1.4, max(0.35, minutes / 70))
    print(color(f"正在办理：{label}  [Space 跳过]", Ink.CYAN))
    skipped = False
    for index in range(total + 1):
        filled = "█" * index + "░" * (total - index)
        percent = round(index / total * 100)
        print(f"\r[{filled}] {percent:>3}%", end="", flush=True)
        if msvcrt is not None and msvcrt.kbhit():
            key = msvcrt.getwch()
            if key == " ":
                skipped = True
                break
        time.sleep(seconds / total)
    suffix = "已跳过" if skipped else "完成"
    print(color(f"\r[{'█' * total}] {suffix}" + " " * 8, Ink.GREEN))


def presentation_clock(minutes: int) -> str:
    hour, minute = divmod(max(0, int(minutes)) % (24 * 60), 60)
    return f"{hour:02d}:{minute:02d}"


def presentation_fast_mode() -> bool:
    disabled = os.getenv("NO_ANIMATION", "").strip().lower() in {"1", "true", "yes", "on"}
    is_tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
    return disabled or not is_tty


def wait_presentation_beat(seconds: float) -> None:
    """短暂展示一幕；Space 只跳过当前幕，不要求 Enter。"""
    if presentation_fast_mode():
        return
    deadline = time.monotonic() + max(0.2, min(2.0, float(seconds)))
    while time.monotonic() < deadline:
        if msvcrt is not None and msvcrt.kbhit():
            key = msvcrt.getwch()
            if key == " ":
                return
        time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))


def play_tui_sequence(title: str, beats: Iterable[PresentationBeat]) -> None:
    """办公终端式短演出；快速模式展开摘要，普通模式逐幕自动续播。"""
    sequence = list(beats)
    if not sequence:
        return
    if presentation_fast_mode():
        clear()
        banner(f"{title} · 快速回放")
        for beat in sequence:
            panel(
                f"{beat.stamp}｜{beat.source}｜{beat.title}",
                beat.lines,
                beat.tone or Ink.CYAN,
            )
        return
    for index, beat in enumerate(sequence, 1):
        clear()
        banner(f"{title} · {index}/{len(sequence)}")
        panel(
            f"{beat.stamp}｜{beat.source}",
            [beat.title, *beat.lines],
            beat.tone or Ink.CYAN,
        )
        print(color("[Space] 跳过当前片段｜自动继续", Ink.DIM))
        wait_presentation_beat(beat.seconds)


STATE_RESULT_FIELDS = {
    "funds": "经费",
    "staff_available": "警力",
    "compliance": "管理秩序",
    "care": "医疗人文",
    "safety": "监管安全",
    "records": "卷宗台账",
    "morale": "队伍士气",
    "deterrence": "威慑",
    "institutional_trust": "制度信任",
    "procedure": "程序",
    "darkness": "黑幕",
    "political_capital": "政治资本",
    "organizational_cover": "组织保护",
    "evidence_pressure": "证据压力",
    "blackmail_pressure": "黑函要挟",
    "exposure": "暴露热度",
    "secrecy": "保密控制",
    "coerced_intelligence": "待核情报",
    "secret_funds": "秘密账",
    "corruption_heat": "腐败热度",
    "staff_loyalty": "人员忠诚",
    "staff_knowledge": "知情人员",
}

PERSON_RESULT_FIELDS = {
    "health": "健康",
    "mental": "心理",
    "risk": "风险",
    "rights": "权利",
    "record": "个人档案",
    "obedience": "服从",
    "fear": "恐惧",
    "trust": "信任",
    "resentment": "怨恨",
    "dependence": "依赖",
    "resistance": "抵抗",
    "trauma": "创伤",
    "confession_reliability": "陈述可信",
    "coerced_intelligence": "个人待核情报",
}


def action_snapshot(state: GameState, person: Optional[Detainee] = None) -> dict:
    return {
        "state": {key: getattr(state, key) for key in STATE_RESULT_FIELDS},
        "person": ({key: getattr(person, key) for key in PERSON_RESULT_FIELDS} if person else {}),
    }


def action_delta_lines(before: dict, state: GameState, person: Optional[Detainee] = None) -> list[str]:
    lines: list[str] = []
    for key, label in STATE_RESULT_FIELDS.items():
        old = before.get("state", {}).get(key, getattr(state, key))
        new = getattr(state, key)
        if new != old:
            lines.append(f"{label} {old}  {new - old:+d}  → {new}")
    if person is not None:
        for key, label in PERSON_RESULT_FIELDS.items():
            old = before.get("person", {}).get(key, getattr(person, key))
            new = getattr(person, key)
            if new != old:
                lines.append(f"{label} {old}  {new - old:+d}  → {new}")
    return lines or ["数值无变化；业务记录已经写入台账。"]


def person_reaction(person: Detainee, event: str) -> str:
    reactions = {
        "medical": {
            "强硬": "别把检查当成恩惠，把结果告诉我。",
            "谨慎": "他逐项确认检查内容，最后低声问了一句结果。",
            "讨好": "他连声答应配合，又追问是否还会安排复诊。",
            "沉默": "他卷起袖口，全程只在被问到时点头。",
            "讥讽": "他笑了一下：这里终于也有认真看人的时候。",
            "混乱": "他反复说自己没事，手却一直在抖。",
        },
        "hygiene": {
            "强硬": "他接过用品，要求把缺失和损坏都写进登记。",
            "谨慎": "他先检查封口和尺码，确认后才签字。",
            "讨好": "他迅速配合，反复说不会耽误队伍时间。",
            "沉默": "他抱起换洗衣物，没有说话。",
            "讥讽": "他看着镜子说：至少今天看起来还像个人。",
            "混乱": "他把用品清点了两遍，仍担心少了什么。",
        },
        "interrogation": {
            "强硬": "他盯着门口：手续齐不齐，你们自己最清楚。",
            "谨慎": "他先问办案机关和文书编号，再决定是否开口。",
            "讨好": "他急着表示愿意配合，希望尽快结束。",
            "沉默": "他把问题听完，长时间没有回答。",
            "讥讽": "他冷笑着问：这一次说什么才算你们想听的？",
            "混乱": "他的叙述来回跳跃，多次要求重新说明问题。",
        },
        "discipline": {
            "强硬": "他要求把自己的陈述一字不漏地记进去。",
            "谨慎": "他盯着证据清单，逐条指出自己不同意的地方。",
            "讨好": "他立刻认错，又试探处分能不能轻一点。",
            "沉默": "他听完决定，只在送达页上签了名字。",
            "讥讽": "他把决定书折好：规矩总算轮到纸上了。",
            "混乱": "他一会儿承认、一会儿否认，情绪明显失控。",
        },
        "execution": {
            "强硬": "他把每个字说得很慢，要求在场的人听清楚。",
            "谨慎": "他反复确认自己的陈述是否已经原样记录。",
            "讨好": "他努力压住声音，希望最后的请求能被答应。",
            "沉默": "他沉默很久，最后只重复了一遍遗言。",
            "讥讽": "他笑得很轻：到最后，你们总算肯认真记一句话。",
            "混乱": "他的语句断断续续，需要书记员多次复述确认。",
        },
        "batch": {
            "强硬": "他跟着队列移动，但一直观察工作人员是否按名单办事。",
            "谨慎": "他核对自己的编号后才进入队列。",
            "讨好": "他主动站到指定位置，生怕成为例外。",
            "沉默": "他安静完成流程，很快回到监室。",
            "讥讽": "他低声说：今天总算不是只在表格里完成。",
            "混乱": "他两次走错队列，需要工作人员重新引导。",
        },
    }
    selected = reactions.get(event, reactions["batch"]).get(person.temperament, "他没有立即回应。")
    person.current_emotion = (
        "愤怒" if person.resentment >= 70 else
        "恐惧" if person.fear >= 70 else
        "信任" if person.trust >= 65 else
        "戒备"
    )
    memory = f"{event}：{selected}"
    person.memories.append(memory)
    person.memories = person.memories[-12:]
    return f"{person.name}（{person.temperament}／{person.current_emotion}）：{selected}"


def show_action_result(
    state: GameState,
    person: Optional[Detainee],
    before: dict,
    summary: str,
    *,
    grade: str = "成功",
    event: str = "batch",
    reaction_lines: Optional[list[str]] = None,
    discoveries: Optional[list[str]] = None,
    risks: Optional[list[str]] = None,
    tone: str = Ink.GREEN,
) -> None:
    panel(f"办理结果｜{grade}", [summary], tone)
    if reaction_lines:
        panel("人物反应", reaction_lines, Ink.MAGENTA)
    elif person is not None:
        panel("人物反应", [person_reaction(person, event)], Ink.MAGENTA)
    panel("立即变化", action_delta_lines(before, state, person), Ink.CYAN)
    if discoveries:
        panel("发现事项", discoveries, Ink.YELLOW)
    if risks:
        panel("后续事项", risks, Ink.RED)
    pause()


def commit_business(
    state: GameState,
    *,
    cost: int,
    minutes: int,
    label: str,
) -> bool:
    if not spend(state, cost, label):
        return False
    if advance_time(state, minutes, label):
        return True
    if not state.unlimited_resources:
        state.funds += cost
    return False


def change_metric(state: GameState, key: str, amount: int) -> None:
    setattr(state, key, clamp(getattr(state, key) + amount))


def risk_label(value: int) -> str:
    if value >= 75:
        return color("极高", Ink.RED)
    if value >= 55:
        return color("较高", Ink.YELLOW)
    return color("一般", Ink.GREEN)


def stage_tone(stage: Stage) -> str:
    if stage in {Stage.APPROVED, Stage.EXECUTION, Stage.MORTUARY, Stage.AFTERCARE}:
        return Ink.RED
    if stage in {Stage.STAYED, Stage.RETRIAL, Stage.REPRIEVED}:
        return Ink.YELLOW
    if stage is Stage.CLOSED:
        return Ink.DIM
    return Ink.CYAN


def select_detainee(
    state: GameState,
    predicate: Optional[Callable[[Detainee], bool]] = None,
    title: str = "选择在押人员",
) -> Optional[Detainee]:
    people = [d for d in state.detainees if predicate(d)] if predicate else state.active_detainees
    clear()
    banner(title)
    if not people:
        panel("提示", ["当前没有符合条件的人员。"], Ink.YELLOW)
        pause()
        return None
    lines = []
    for index, person in enumerate(people, 1):
        lines.append(
            f"{index:>2}. {person.uid}  {person.name}  {person.sex}/{person.age}岁  "
            f"{color(person.stage.value, stage_tone(person.stage))}  "
            f"健康{person.health} 心理{person.mental} 风险{risk_label(person.risk)}"
        )
    panel(title, lines)
    answer = ask("输入序号；直接回车返回：")
    if not answer:
        return None
    if answer.isdigit() and 1 <= int(answer) <= len(people):
        return people[int(answer) - 1]
    print(color("序号无效。", Ink.YELLOW))
    pause()
    return None


def remaining_label(person: Detainee) -> str:
    if person.stage is Stage.APPROVED:
        return color(f"执行衔接期限剩余 {person.event_due} 日", Ink.RED)
    if person.stage is Stage.EXECUTION:
        return color("执行日勤务必须由玩家逐步办理", Ink.RED)
    if person.stage is Stage.MORTUARY:
        return "遗体链条待办理"
    if person.stage in {
        Stage.APPEAL, Stage.SECOND, Stage.SPC_REVIEW, Stage.RETRIAL,
        Stage.STAYED, Stage.REPRIEVED,
    }:
        return f"预计节点变化还有 {person.event_due} 日"
    return "无自动期限"


def person_detail(person: Detainee) -> list[str]:
    lines = [
        f"编号：{person.uid}    姓名：{person.name}    性别：男（本所固定）    年龄：{person.age}",
        f"户籍地：{person.hometown}",
        f"案由：{person.charge}（仅为虚构标签，不展示案情细节）",
        f"诉讼／执行节点：{color(person.stage.value, stage_tone(person.stage))}    {remaining_label(person)}",
        f"羁押：{person.days_held}日    监室：{person.cell}",
        f"健康：{gauge(person.health)}    心理：{gauge(person.mental)}",
        f"权利保障：{gauge(person.rights)}    文书完整：{gauge(person.record)}",
        f"风险评估：{person.risk}（{risk_label(person.risk)}）",
        f"律师：{person.lawyer_status}    家属：{person.family_status}",
        f"男性体格：{person.height_cm}cm／{person.weight_kg}kg／胸围{person.chest_cm}／腰围{person.waist_cm}／"
        f"鞋码{person.shoe_size}／{person.male_build}    支配性{person.dominance} 受欺凌风险{person.vulnerability}",
        f"特别记录：{person.special_note}    男性健康：{person.male_health_status}",
        f"男式衣被：{person.clothing_size}码／所服{person.uniform_sets}套／平角内裤{person.underwear_sets}条／"
        f"男式布鞋{'有' if person.shoes_issued else '无'}／被褥{'有' if person.bedding_issued else '无'}／"
        f"男式冬衣{'有' if person.winter_coat_issued else '无'}／换洗间隔{person.laundry_age}日",
        f"洗浴理容：洗漱包{'有' if person.hygiene_kit_issued else '无'}／距淋浴{person.bath_age}日／"
        f"距剃须{person.shave_age}日／距理发{person.haircut_age}日    {person.grooming_status}",
        f"男性安全检查：{person.body_search_status}",
        f"戒具：{person.restraint_type if person.restraint_type == '无' else person.restraint_size + person.restraint_type}    "
        f"使用理由：{person.restraint_reason or '无'}    "
        f"皮肤巡检：{person.restraint_skin}",
        f"室外活动：累计{person.outdoor_sessions}次／连续缺失{person.outdoor_missed}日    "
        f"行为表现：{person.conduct}    纪律状态：{person.discipline_status}",
        f"关系与控制：服从{person.obedience}／恐惧{person.fear}／信任{person.trust}／"
        f"怨恨{person.resentment}／依赖{person.dependence}    欲望压力{person.desire_pressure}",
        f"用刑档案：{person.coercion_sessions}次／最近{person.last_coercion}    "
        f"抵抗{person.resistance} 创伤{person.trauma} 口供可信{person.confession_reliability} 情报{person.coerced_intelligence}",
    ]
    if person.stage in {Stage.EXECUTION, Stage.MORTUARY, Stage.AFTERCARE}:
        lines.append(
            f"执行方法：{person.execution_method}    执行场所：{person.execution_site}    "
            f"主执行人：{person.execution_operator}    死亡确认：{'完成' if person.death_verified else '未完成'}"
        )
    if person.stage in {Stage.MORTUARY, Stage.AFTERCARE}:
        lines.append(
            f"遗体位置：{person.body_location}    尸检：{person.autopsy_result}    "
            f"遗留形态：{person.remains_form}"
        )
    if person.outcome:
        lines.append(f"办理结果：{person.outcome}")
    return lines


def show_roster(state: GameState) -> None:
    while True:
        clear()
        banner(f"{state.facility_name} · 在押台账")
        active = state.in_custody_detainees
        postmortem = [d for d in state.detainees if d.stage in {Stage.MORTUARY, Stage.AFTERCARE}]
        closed = [d for d in state.detainees if d.stage is Stage.CLOSED]
        lines = []
        for index, person in enumerate(active, 1):
            deadline = f" / {person.event_due}日" if person.event_due else ""
            lines.append(
                f"{index:>2}. {person.uid}  {person.name:<4}  {person.stage.value}{deadline}  "
                f"健{person.health:>3} 心{person.mental:>3} 权{person.rights:>3} 档{person.record:>3}"
            )
        if not lines:
            lines.append("当前无在押人员。")
        panel(f"成年男性在押 {len(active)} / 核定容量 {state.capacity}", lines)
        print(
            f"[1-{len(active)}] 查看个人档案   [P] 身后事项({len(postmortem)})   "
            f"[A] 归档人员({len(closed)})   [Enter] 返回"
        )
        command = ask("选择：")
        if not command:
            return
        if command == "a":
            show_archive(state)
        elif command == "p":
            clear()
            banner("遗体与身后事项台账")
            panel(
                "待办",
                [
                    f"{index}. {d.uid}  {d.name}  {d.stage.value}  {d.body_location}  {d.remains_form}"
                    for index, d in enumerate(postmortem, 1)
                ] or ["当前无身后事项。"],
                Ink.MAGENTA,
            )
            selected = ask("输入序号查看；直接回车返回：")
            if selected.isdigit() and 1 <= int(selected) <= len(postmortem):
                show_person(state, postmortem[int(selected) - 1])
        elif command.isdigit() and 1 <= int(command) <= len(active):
            show_person(state, active[int(command) - 1])


def action_person_record_dark(state: GameState, person: Detainee) -> None:
    clear()
    banner(f"个人档案暗线 · {person.name}")
    panel(
        "当前依据",
        [
            f"风险{person.risk}  案件关注{person.case_attention}  文书完整{person.record}",
            f"服从{person.obedience}  恐惧{person.fear}  信任{person.trust}  怨恨{person.resentment}",
            f"可利用记忆：{len(person.memories)}条    秘密卷：{len(state.secrets)}项",
        ],
        Ink.YELLOW,
    )
    panel(
        "具体做法",
        [
            "1. 改写评估｜10分钟｜移出公开风险名单｜历史记录复核风险",
            "2. 重点控制｜10分钟｜提高威慑与盯防优先级｜差别待遇与申诉风险",
            "3. 利用秘密｜15分钟｜换取服从或情报｜人物记忆与谈话证据风险",
            "[Enter] 返回个人档案",
        ],
        Ink.YELLOW,
    )
    choice = ask("决定：", {"", "1", "2", "3"})
    if not choice:
        return
    if choice == "3" and not (person.memories or state.secrets):
        panel("没有可利用内容", ["当前人物记忆和秘密卷都为空；该做法不能凭空生效。"], Ink.YELLOW)
        pause()
        return
    minutes = 15 if choice == "3" else 10
    before = action_snapshot(state, person)
    if not commit_business(state, cost=0, minutes=minutes, label=f"处理{person.name}个人档案暗线"):
        pause()
        return
    if choice == "1":
        option_id = "record.rewrite"
        old_risk = person.risk
        person.risk = clamp(person.risk - 18)
        person.case_attention = max(0, person.case_attention - 2)
        person.record = clamp(person.record - 8)
        apply_person_feedback(person, trust=-6, resentment=5)
        change_metric(state, "records", -5)
        change_metric(state, "evidence_pressure", 5)
        order = record_domain_dark_choice(
            state, option_id, person=person, collaborator="个人档案经办人",
            witness="医务与监区值班人员", evidence=9,
            order_kind="个人评估复核", due_days=state.randint(3, 6), priority="较高",
        )
        result = f"公开风险评估从{old_risk}改为{person.risk}，案件关注暂时下降；历史依据没有同步改变。"
        reaction = f"{person.name}看见自己突然被写成低风险，反而追问你准备把他送去哪里。"
    elif choice == "2":
        option_id = "record.target"
        person.risk = clamp(person.risk + 12)
        person.case_attention += 2
        apply_person_feedback(person, obedience=4, fear=6, trust=-7, resentment=9)
        change_metric(state, "deterrence", 4)
        change_metric(state, "staff_loyalty", 2)
        change_metric(state, "evidence_pressure", 4)
        order = record_domain_dark_choice(
            state, option_id, person=person, collaborator="监区值班负责人",
            witness="执行重点盯防的下属", evidence=8,
            order_kind="重点标记申诉", due_days=state.randint(3, 6), priority="较高",
        )
        result = "该人被列为重点控制对象，下属立即提高盯防优先级；标记没有新增事实依据。"
        reaction = f"{person.name}很快发现每次起身都有人跟着，开始记录每一班值班人员的姓名。"
    else:
        option_id = "record.exploit_secret"
        person.coerced_intelligence += 1
        state.coerced_intelligence += 1
        apply_person_feedback(person, obedience=5, fear=4, trust=-9, resentment=7, dependence=4)
        person.confession_reliability = clamp(person.confession_reliability - 6)
        change_metric(state, "deterrence", 2)
        change_metric(state, "evidence_pressure", 5)
        order = record_domain_dark_choice(
            state, option_id, person=person, collaborator="个人谈话经办人",
            witness="谈话记录人员", evidence=9,
            order_kind="人物秘密反噬", due_days=state.randint(2, 5), priority="紧急",
        )
        result = "档案中的私人秘密被拿来交换服从，取得一条待核情报；人物信任和陈述可信度下降。"
        reaction = f"{person.name}听见那段只在旧谈话中出现的内容，停了很久，随后给出一个过分顺从的答案。"
    person.history.append(f"{state.today.isoformat()} 个人档案暗线：{result}")
    state.add_log(f"{person.name}个人档案暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
    show_action_result(
        state, person, before, result, grade="有代价的成功",
        reaction_lines=[reaction],
        risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
        tone=Ink.YELLOW,
    )


def show_person(state: GameState, person: Detainee) -> None:
    while True:
        clear()
        banner(f"个人监管档案 · {person.name}")
        panel("基本信息", person_detail(person), stage_tone(person.stage))
        character_lines = [
            f"性格：{person.temperament}    口吻：{person.speech_style}    当前情绪：{person.current_emotion}",
            *([f"记忆：{item}" for item in person.memories[-3:]] or ["记忆：尚未与所长形成明确互动记忆。"]),
        ]
        if person.stage in {Stage.APPROVED, Stage.EXECUTION}:
            character_lines.append(f"已登记遗言：{person.last_words}")
        panel("人物状态", character_lines, Ink.MAGENTA)
        if person.stage is Stage.INTAKE:
            panel("收押清单", [f"{'✓' if done else '○'} {label}" for key, label in INTAKE_TASK_LABELS.items() for done in [person.intake_tasks[key]]])
        if person.stage is Stage.APPROVED:
            panel("执行衔接清单", [f"{'✓' if person.exec_tasks[key] else '○'} {label}" for key, label in EXEC_TASK_LABELS.items()], Ink.RED)
        if person.stage is Stage.EXECUTION:
            panel("执行日清单", [f"{'✓' if person.execution_tasks[key] else '○'} {label}" for key, label in EXECUTION_TASK_LABELS.items()], Ink.RED)
        if person.stage is Stage.MORTUARY:
            panel("遗体检验与收殓", [f"{'✓' if person.mortuary_tasks[key] else '○'} {label}" for key, label in MORTUARY_TASK_LABELS.items()], Ink.MAGENTA)
        if person.stage is Stage.AFTERCARE:
            panel("身后事务清单", [f"{'✓' if person.after_tasks[key] else '○'} {label}" for key, label in AFTER_TASK_LABELS.items()], Ink.MAGENTA)
        panel("个人纪要（最近八条）", person.history[-8:] or ["暂无记录。"])

        if not person.in_custody:
            pause("按回车键返回人员台账……")
            return

        actions = [
            "1. 衣被洗浴",
            "2. 医疗心理",
            "3. 提审诉讼",
            "4. 戒具管理",
            "5. 纪律处理",
        ]
        if person.stage is Stage.INTAKE:
            actions.append("6. 继续收押")
        elif person.stage is Stage.APPROVED:
            actions.append("6. 执行准备")
        elif person.stage is Stage.EXECUTION:
            actions.append("6. 执行日")
        actions.append("7. 档案标记")
        panel("直接办理", actions + ["[Enter] 返回人员台账"], Ink.CYAN)
        allowed = {"", "1", "2", "3", "4", "5", "7"}
        if person.stage in {Stage.INTAKE, Stage.APPROVED, Stage.EXECUTION}:
            allowed.add("6")
        command = ask("选择：", allowed)
        if not command:
            return
        if command == "1":
            action_clothing(state, person)
        elif command == "2":
            action_medical(state, person)
        elif command == "3":
            action_person_legal(state, person)
        elif command == "4":
            action_restraints(state, person)
        elif command == "5":
            action_discipline(state, person)
        elif command == "7":
            action_person_record_dark(state, person)
        elif person.stage is Stage.INTAKE:
            run_intake_workflow(state, person)
        elif person.stage is Stage.APPROVED:
            action_execution_preparation(state, person)
        else:
            action_execution_day(state, person)


def show_archive(state: GameState) -> None:
    clear()
    banner("结案与交付档案")
    closed = [d for d in state.detainees if d.stage is Stage.CLOSED]
    lines = [f"{d.uid}  {d.name}  {d.outcome or '已归档'}" for d in closed]
    panel("归档卷宗", lines or ["尚无结案卷宗。"], Ink.MAGENTA)
    pause()


def alerts(state: GameState) -> list[str]:
    items: list[tuple[int, str]] = []
    for task in state.pending_tasks[-5:]:
        items.append((92, f"待补办：{task}"))
    for person in state.active_detainees:
        if person.stage is Stage.INTAKE and person.days_in_stage >= 1:
            undone = sum(not value for value in person.intake_tasks.values())
            items.append((85, f"{person.name}收押流程尚缺 {undone} 项"))
        if person.health < 45:
            items.append((95, f"{person.name}健康评分 {person.health}，需要医疗干预"))
        if person.mental < 38:
            items.append((92, f"{person.name}心理评分 {person.mental}，需要危机干预"))
        if person.in_custody and (
            person.uniform_sets < 2 or person.underwear_sets < 2
            or not person.shoes_issued or not person.bedding_issued
        ):
            items.append((83, f"{person.name}衣被配发不完整"))
        if person.in_custody and person.laundry_age >= 7:
            items.append((80 + min(10, person.laundry_age), f"{person.name}衣被已 {person.laundry_age} 日未洗晒更换"))
        if person.in_custody and not person.hygiene_kit_issued:
            items.append((88, f"{person.name}缺少男用洗漱包与个人浴巾"))
        if person.in_custody and person.bath_age >= 4:
            items.append((84 + min(8, person.bath_age), f"{person.name}已 {person.bath_age} 日未安排男浴室淋浴"))
        if person.in_custody and (person.shave_age >= 8 or person.haircut_age >= 35):
            items.append((82, f"{person.name}男性理发／剃须或胡须状态登记逾期"))
        if person.restraint_type != "无":
            if person.restraint_review_due <= 0:
                items.append((98, f"{person.name}正在使用{person.restraint_type}，必要性复核已经到期"))
            if person.restraint_skin < 60:
                items.append((96, f"{person.name}戒具接触部位评分 {person.restraint_skin}，须立即医检"))
        if person.in_custody and person.outdoor_missed >= 3 and person.confinement_days <= 0:
            items.append((87, f"{person.name}连续 {person.outdoor_missed} 日未安排室外活动"))
        if person.violation_pending:
            items.append((91, f"{person.name}有违纪事实待调查处理"))
        if person.force_incident:
            items.append((99, f"{person.name}有强制处置事件未闭环"))
        if person.trauma >= 70:
            items.append((97, f"{person.name}用刑创伤达到 {person.trauma}，可能崩溃或突然死亡"))
        if person.confession_reliability <= 30 and person.coerced_intelligence:
            items.append((84, f"{person.name}被迫提供的材料高度失真"))
        if person.stage is Stage.APPROVED:
            undone = sum(not value for value in person.exec_tasks.values())
            items.append((100 - person.event_due, f"{person.name}衔接期限 {person.event_due} 日，清单尚缺 {undone} 项"))
        if person.stage is Stage.EXECUTION:
            undone = sum(not value for value in person.execution_tasks.values())
            items.append((100, f"{person.name}已进入玩家执行日，清单尚缺 {undone} 项"))
        if person.stage is Stage.MORTUARY:
            undone = sum(not value for value in person.mortuary_tasks.values())
            items.append((94, f"{person.name}遗体接收、尸检与入殓清单尚缺 {undone} 项"))
        if person.stage is Stage.AFTERCARE and person.days_in_stage > 6 and not person.after_tasks["burial"]:
            items.append((88, f"{person.name}骨灰／遗体处置记录尚未闭环"))
    two_day_food_need = sum(
        (3 if person.weight_kg >= 85 or person.male_build == "魁梧" else 2) * 2
        for person in state.in_custody_detainees
    )
    if state.food_stock < two_day_food_need:
        items.append((93, "按成年男性体格分级计算，伙食库存不足两日"))
    if state.medicine_stock < 12:
        items.append((84, "常用药械库存偏低"))
    if state.facility_condition < 45:
        items.append((82, "监区设施存在集中维修需求"))
    low_male_facilities = [name for name, value in state.male_facilities.items() if value < 40]
    if low_male_facilities:
        items.append((90, "男性专用设施停用：" + "、".join(low_male_facilities)))
    if state.staff_available < 45:
        items.append((86, "可用警力偏低，排班接近红线"))
    if state.exposure >= 70:
        items.append((99, f"用刑黑幕暴露热度达到 {state.exposure}，上级可能切割你"))
    elif state.exposure >= 45:
        items.append((89, f"审讯室风声正在扩散，暴露热度 {state.exposure}"))
    items.sort(key=lambda pair: pair[0], reverse=True)
    return [text for _, text in items[:7]]


def score(state: GameState) -> int:
    institutional = (
        state.compliance * 3 + state.safety * 2 + state.care * 2
        + state.records * 2 + state.morale
    )
    outcomes = (
        state.closed_cases * 28 + state.prison_transfers * 20
        + state.stays_reported * 18 + state.executions_coordinated * 10
        + state.interrogations_completed * 2 + state.outdoor_sessions
        + state.disciplinary_actions * 2 + state.force_incidents_resolved * 2
        + state.coerced_intelligence + state.player_executions * 16
        + state.cremations_completed * 3 + state.burials_completed * 4
    )
    penalty = state.major_incidents * 90 + state.exposure * 2 + state.coercion_deaths * 120
    return max(0, institutional + outcomes - penalty)


def dashboard(state: GameState) -> None:
    clear()
    banner(f"监管业务综合平台 {VERSION_LABEL} · {state.today.isoformat()} · 第{state.day}日")
    occupancy = len(state.in_custody_detainees)
    postmortem = sum(d.stage in {Stage.MORTUARY, Stage.AFTERCARE} for d in state.detainees)
    summary = [
        f"单位：{state.facility_name}    用户：所长 {state.warden_name}    模式：{state.mode}",
        f"值班时间：{color(clock_label(state), Ink.YELLOW)}    难度：{state.difficulty}    内部网络：正常",
        f"成年男性在押：{occupancy}/{state.capacity}    身后事项：{postmortem}件    可用警力：{state.staff_available}%    经费：{money(state.funds)}",
        f"伙食库存：{state.food_stock}份    药械库存：{state.medicine_stock}单位    当前评分：{score(state)}",
        f"威慑：{state.deterrence}    信任：{state.institutional_trust}    程序：{state.procedure}    黑幕：{state.darkness}",
        f"证据压力：{state.evidence_pressure}    组织保护：{state.organizational_cover}    调查阶段：{state.investigation_stage}",
        f"秘密账：¥{state.secret_funds:,}    腐败热度：{state.corruption_heat}    人员忠诚：{state.staff_loyalty}    知情人：{state.staff_knowledge}",
    ]
    panel("当前会话", summary, Ink.CYAN)
    metrics = [
        f"上级控制  {gauge(state.compliance)}    监管安全  {gauge(state.safety)}",
        f"医疗人文  {gauge(state.care)}    卷宗台账  {gauge(state.records)}",
        f"队伍士气  {gauge(state.morale)}    设施状态  {gauge(state.facility_condition)}",
    ]
    panel("六项指标", metrics)
    urgent = alerts(state)
    panel("值班提示", [f"! {item}" for item in urgent] if urgent else ["无红色预警；继续保持日常巡诊与台账检查。"], Ink.RED if urgent else Ink.GREEN)
    panel("最近动态", state.logs[-5:] or ["暂无。"], Ink.MAGENTA)


def ensure_intake_workflow(state: GameState, person: Detainee) -> dict:
    if person.intake_workflow:
        work = person.intake_workflow
        already_begun = bool(work.get("documents_viewed")) or any(person.intake_tasks.values())
        work.setdefault("arrival_scene_seen", already_begun)
        work.setdefault(
            "admission_scene_seen",
            bool(person.intake_tasks.get("housing")) or work.get("status") == "已完成",
        )
        return work
    person.intake_workflow = {
        "status": "办理中",
        "phase": 1,
        "documents_viewed": [],
        "identity_issue": state.choice(["无", "无", "出生日期差一日", "照片清晰度不足", "文书编号末位冲突"]),
        "property_item": state.choice(["现金、银行卡与钥匙", "手机与两张SIM卡", "未标识处方药", "金属挂件与折叠工具"]),
        "phase2_signed": False,
        "arrival_scene_seen": False,
        "admission_scene_seen": False,
    }
    return person.intake_workflow


def intake_arrival_reaction(person: Detainee) -> str:
    lines = {
        "强硬": "他下车后先看门岗和摄像头，直到被点名才转向移交窗口。",
        "谨慎": "他反复核对押送人员手里的姓名牌，没有主动开口。",
        "讨好": "他紧跟口令站到标线内，几次想询问接下来要办什么。",
        "沉默": "他提着随身物品袋走进收押区，全程没有抬头。",
        "讥讽": "他看了一眼门上的单位名称，低声说这里比卷宗写得气派。",
        "混乱": "他在门禁前停错两次位置，不断确认自己是不是已经到地方。",
    }
    return lines.get(person.temperament, "他在押送人员指引下进入收押区。")


def intake_admission_reaction(person: Detainee) -> str:
    if person.resentment >= 65:
        return "他在监室门口停了一步，要求记住今天每一名经办人员。"
    if person.fear >= 65:
        return "第二道门关闭时，他的呼吸明显变快，却没有提出新的要求。"
    if person.trust >= 65:
        return "进门前，他回头确认先前答应的申请是否仍会继续办理。"
    lines = {
        "强硬": "他站在门口扫过监室内的人，自己选择了靠墙的位置。",
        "谨慎": "他先看床位、门牌和同监人员，确认编号后才跨过门槛。",
        "讨好": "他立即按值班员指示整理衣物，努力让自己不成为新的麻烦。",
        "沉默": "他抱着配发物品进入监室，只在点名时应了一声。",
        "讥讽": "他看着门牌笑了一下，说这回总算知道自己住在哪里。",
        "混乱": "他把床位号念了几遍，仍不时回头看已经关闭的通道门。",
    }
    return lines.get(person.temperament, "他带着配发物品进入指定监室。")


def intake_arrival_beats(state: GameState, person: Detainee, work: dict) -> list[PresentationBeat]:
    base = state.clock_minutes
    material_status = "系统标记存在待核项" if work.get("identity_issue") != "无" else "移送材料形式完整"
    return [
        PresentationBeat(
            presentation_clock(base),
            "外围门岗",
            "押送车辆到达",
            (
                "门岗登记一辆法院押送车辆，男子收押区收到开门请求。",
                f"移送对象：{person.uid}｜{person.name}｜{person.age}岁｜{person.charge}",
            ),
            Ink.YELLOW,
            1.1,
        ),
        PresentationBeat(
            presentation_clock(base + 2),
            "收押区门禁",
            "对象进入控制区域",
            (
                intake_arrival_reaction(person),
                f"当前表现：{person.temperament}｜{person.current_emotion}｜风险{person.risk}",
            ),
            Ink.CYAN,
            1.2,
        ),
        PresentationBeat(
            presentation_clock(base + 4),
            "移交窗口",
            "文书与随身物交到所方",
            (
                f"材料状态：{material_status}。具体疑点必须由玩家查看三份材料后判断。",
                f"待清点物品：{work.get('property_item', '随身物品袋')}。",
            ),
            Ink.YELLOW if work.get("identity_issue") != "无" else Ink.GREEN,
            1.2,
        ),
        PresentationBeat(
            presentation_clock(base + 6),
            "监管业务平台",
            "收押工单已经建立",
            (
                f"固定对象：{person.uid} {person.name}，办理过程中不再重复选择人员。",
                "下一步：身份与风险核验。演出没有替你完成任何收押项目。",
            ),
            Ink.MAGENTA,
            1.0,
        ),
    ]


def intake_admission_beats(state: GameState, person: Detainee) -> list[PresentationBeat]:
    base = state.clock_minutes
    if "A01" in person.cell:
        cell_note = "监室内一名强势人员抬头观察，新收人员被安排进入夜间关注名单。"
    elif "B02" in person.cell:
        cell_note = "监室人数较少，值班员再次交代近期夜间冲突情况。"
    elif "C03" in person.cell:
        cell_note = "门口张贴从严管理提示，同案关系风险仍留在台账。"
    else:
        cell_note = "重点观察室保持单独收押，心理状态将由夜班继续记录。"
    return [
        PresentationBeat(
            presentation_clock(base),
            "监区调度",
            "分监决定正式签发",
            (
                f"去向：{person.cell}",
                f"风险{person.risk}｜支配性{person.dominance}｜受欺凌风险{person.vulnerability}",
            ),
            Ink.YELLOW,
            1.0,
        ),
        PresentationBeat(
            presentation_clock(base + 1),
            "监区通道",
            "押送进入正式监区",
            (
                "门禁依次确认收押编号、监室和当班接收人员。",
                intake_admission_reaction(person),
            ),
            Ink.CYAN,
            1.2,
        ),
        PresentationBeat(
            presentation_clock(base + 2),
            "监室门禁",
            f"{person.name}进入{person.cell}",
            (
                cell_note,
                f"人员状态：服从{person.obedience}｜恐惧{person.fear}｜信任{person.trust}｜怨恨{person.resentment}",
            ),
            Ink.MAGENTA,
            1.3,
        ),
        PresentationBeat(
            presentation_clock(base + 3),
            "正式在押台账",
            "收押流程闭环",
            (
                f"{person.uid}的状态已从待收押更新为{person.stage.value}。",
                "身份、身体财物、衣被理容、权利告知和分监记录均保留在个人档案。",
            ),
            Ink.GREEN,
            1.1,
        ),
    ]


def play_intake_arrival_scene(state: GameState, person: Detainee, work: dict) -> bool:
    if work.get("arrival_scene_seen"):
        return False
    play_tui_sequence("收押入监 · 到所移交", intake_arrival_beats(state, person, work))
    work["arrival_scene_seen"] = True
    person.memories.append("被押送到所并在门岗、门禁和移交窗口完成到所交接")
    person.memories = person.memories[-12:]
    person.history.append(f"{state.today.isoformat()} 押送到所，收押工单建立。")
    state.add_log(f"{person.name}押送到所；收押工单已建立并等待玩家办理。")
    return True


def play_intake_admission_scene(state: GameState, person: Detainee, work: dict) -> bool:
    if work.get("admission_scene_seen") or not person.intake_tasks.get("housing"):
        return False
    play_tui_sequence("收押入监 · 正式入监", intake_admission_beats(state, person))
    work["admission_scene_seen"] = True
    person.memories.append(f"完成全部收押手续后进入{person.cell}")
    person.memories = person.memories[-12:]
    person.history.append(f"{state.today.isoformat()} 入监演出完成，正式进入{person.cell}。")
    state.add_log(f"{person.name}完成收押入监演出，正式进入{person.cell}。")
    return True


def intake_feedback(
    state: GameState,
    person: Detainee,
    *messages: str,
    tone: str = Ink.GREEN,
    wait_for_input: bool = False,
) -> None:
    panel("即时反馈", feedback_lines(person, messages), tone)
    if wait_for_input:
        pause()
        return
    print(color("继续当前收押工单……", Ink.DIM))
    if os.getenv("NO_ANIMATION", "").strip().lower() not in {"1", "true", "yes", "on"}:
        time.sleep(1.0)


def intake_identity_phase(state: GameState, person: Detainee, work: dict) -> None:
    while not person.intake_tasks["identity"]:
        clear()
        banner(f"收押工单 · 身份与风险 · {person.name}")
        issue = work["identity_issue"]
        viewed = set(work.get("documents_viewed", []))
        panel(
            "工单状态",
            [
                f"时间：{clock_label(state)}    阶段：1/3    状态：{work['status']}",
                f"对象：{person.uid}  {person.name}  {person.age}岁  {person.charge}",
                "必须查看三份材料后，才能签署身份核验意见。",
            ],
            Ink.CYAN,
        )
        panel(
            "材料",
            [
                f"1. {'✓' if 'order' in viewed else '○'} 羁押凭证与移送清单",
                f"2. {'✓' if 'photo' in viewed else '○'} 身份照片与人员面貌",
                f"3. {'✓' if 'number' in viewed else '○'} 文书编号、日期与移送机关",
                "4. 签署身份核验意见",
                "[Enter] 暂停办理并返回；进度会保存",
            ],
        )
        command = ask("操作：", {"", "1", "2", "3", "4"})
        if not command:
            return
        if command == "1":
            viewed.add("order")
            panel(
                "羁押凭证",
                [
                    f"姓名：{person.name}    年龄：{person.age}    案由：{person.charge}",
                    f"移送单位：临江市中级人民法院    文书状态：{'存在待核项' if issue != '无' else '形式完整'}",
                ],
            )
            pause()
        elif command == "2":
            viewed.add("photo")
            result = "照片偏暗，面貌仍可辨认" if issue == "照片清晰度不足" else "照片、面貌与基础体征一致"
            panel("照片核验", [result, f"身高记录：{person.height_cm}cm    体格：{person.male_build}"], Ink.YELLOW if issue == "照片清晰度不足" else Ink.GREEN)
            pause()
        elif command == "3":
            viewed.add("number")
            panel(
                "编号与日期",
                [
                    f"移送编号：LJ-FY-{state.day:03d}-{person.uid[-4:]}",
                    f"交接日期：{state.today.isoformat()}",
                    f"系统比对：{issue}",
                ],
                Ink.YELLOW if issue != "无" else Ink.GREEN,
            )
            pause()
        else:
            if len(viewed) < 3:
                intake_feedback(
                    state,
                    person,
                    "材料尚未查看完整，系统拒绝生成签字页。",
                    tone=Ink.YELLOW,
                    wait_for_input=True,
                )
                continue
            panel(
                "核验决定",
                [
                    "1. 逐项复核并补正待核内容（稳妥）",
                    "2. 按现有材料正常接收（快速）",
                    "3. 无视疑点并强行签署（滥权／秘密卷）",
                ],
                Ink.YELLOW,
            )
            decision = ask("决定：", {"1", "2", "3"}, "1")
            if not commit_business(state, cost=40, minutes=25, label=f"核验{person.name}收押身份"):
                pause()
                continue
            if decision == "1":
                work["identity_issue"] = "无"
                person.record = clamp(person.record + 12)
                apply_person_feedback(person, trust=4, obedience=2)
                change_metric(state, "procedure", 4)
                result = "待核项已经向移送机关确认并形成补正说明。"
            elif decision == "2":
                person.record = clamp(person.record + (7 if issue == "无" else 2))
                apply_person_feedback(person, trust=1)
                if issue != "无":
                    change_metric(state, "evidence_pressure", 2)
                result = "按现有材料接收；未消除的疑点进入后续抽查范围。"
            else:
                person.record = clamp(person.record - 8)
                apply_person_feedback(person, fear=5, resentment=5, trust=-5)
                change_metric(state, "procedure", -8)
                change_metric(state, "darkness", 6)
                change_metric(state, "evidence_pressure", 5)
                state.secrets.append(f"{person.name}收押身份疑点被强行签署")
                order = record_domain_dark_choice(
                    state, "intake.force_identity", person=person,
                    collaborator="收押文书经办人", witness="移送人员与本人", evidence=10,
                    order_kind="收押身份复核", due_days=state.randint(2, 5), priority="紧急",
                )
                result = f"你越过系统警告完成签字；原始疑点进入秘密卷，并生成{order.order_id}。"
            person.intake_tasks["identity"] = True
            person.history.append(f"{state.today.isoformat()} 身份核验：{result}")
            work["phase"] = 2
            intake_feedback(state, person, result)
        work["documents_viewed"] = sorted(viewed)


def intake_body_phase(state: GameState, person: Detainee, work: dict) -> None:
    phase_keys = ["medical", "property", "clothing", "grooming", "rights"]
    while not all(person.intake_tasks[key] for key in phase_keys):
        clear()
        banner(f"收押工单 · 身体、财物与权利 · {person.name}")
        panel(
            "阶段 2/3",
            [
                f"时间：{clock_label(state)}    健康：{person.health}    心理：{person.mental}",
                f"体型：{person.clothing_size}码／鞋码{person.shoe_size}    随身物：{work['property_item']}",
                "每个项目都需要你查看情况并决定处理尺度；完成后留在本工单。",
            ],
            Ink.CYAN,
        )
        labels = {
            "medical": "医疗检查",
            "property": "安全检查与财物",
            "clothing": "衣被配发",
            "grooming": "洗浴理容",
            "rights": "律师与家属",
        }
        panel(
            "办理项目",
            [
                *[
                    f"{index}. {'✓' if person.intake_tasks[key] else '○'} {labels[key]}"
                    for index, key in enumerate(phase_keys, 1)
                ],
                "[Enter] 暂停办理并返回；进度会保存",
            ],
        )
        command = ask("操作：", {"", "1", "2", "3", "4", "5"})
        if not command:
            return
        key = phase_keys[int(command) - 1]
        if person.intake_tasks[key]:
            intake_feedback(
                state,
                person,
                "该项目已经完成，工单保留原始记录。",
                tone=Ink.YELLOW,
                wait_for_input=True,
            )
            continue

        if key == "medical":
            panel(
                "医务意见",
                [
                    f"健康评分：{person.health}    既往情况：{person.special_note}",
                    "1. 完整检查并如实登记",
                    "2. 升级门诊／观察，优先排除风险",
                    "3. 只写‘无异常’，忽略本人陈述",
                ],
            )
            choice = ask("处置：", {"1", "2", "3"}, "1")
            cost = 180 if choice == "1" else 420 if choice == "2" else 30
            minutes = 30 if choice == "1" else 55 if choice == "2" else 10
            if not commit_business(state, cost=cost, minutes=minutes, label=f"为{person.name}办理入所医疗检查"):
                pause()
                continue
            if choice == "1":
                person.health = clamp(person.health + 4)
                person.male_health_status = "入所专项检查完成，既往情况已进入随访"
                apply_person_feedback(person, trust=5)
                change_metric(state, "care", 3)
                result = "医务人员完成检查并让本人确认记录。"
            elif choice == "2":
                person.health = clamp(person.health + 8)
                person.male_health_status = "转入重点观察与门诊复核"
                apply_person_feedback(person, trust=8, dependence=2)
                change_metric(state, "care", 5)
                result = "你批准升级处置，新增一份后续医疗工单。"
            else:
                person.health = clamp(person.health - 2)
                person.male_health_status = "值班记录写为无异常；本人陈述未被采纳"
                apply_person_feedback(person, fear=3, resentment=6, trust=-8)
                change_metric(state, "procedure", -5)
                change_metric(state, "evidence_pressure", 4)
                change_metric(state, "darkness", 3)
                state.secrets.append(f"{person.name}入所伤病陈述被忽略")
                order = record_domain_dark_choice(
                    state, "intake.ignore_injury", person=person,
                    collaborator="收押医务经办人", witness="接诊医生与移送人员", evidence=9,
                    order_kind="入所伤情复核", due_days=state.randint(2, 4), priority="紧急",
                )
                result = f"系统接受简化结论，但医生拒绝在完整检查栏签名；{order.order_id}等待复核。"
            person.intake_tasks[key] = True
            person.history.append(f"{state.today.isoformat()} 入所医疗：{result}")
            intake_feedback(state, person, result)

        elif key == "property":
            if state.male_facilities["男子收押搜身室"] < 40:
                intake_feedback(
                    state,
                    person,
                    "收押室条件不足，必须先整修或启用备用房间。",
                    tone=Ink.RED,
                    wait_for_input=True,
                )
                continue
            panel(
                "安全检查与财物清点",
                [
                    f"发现物品：{work['property_item']}",
                    "1. 双人清点、封存并让本人核对",
                    "2. 只登记主要物品，快速完成",
                    "3. 扣下其中一件，不写入公开清单",
                ],
            )
            choice = ask("处置：", {"1", "2", "3"}, "1")
            if not commit_business(state, cost=30, minutes=20 if choice == "1" else 10, label=f"清点{person.name}随身财物"):
                pause()
                continue
            person.body_search_status = "由两名工作人员完成安全检查并记录体表特征"
            if choice == "1":
                person.personal_clothing_status = f"{work['property_item']}与私人衣物完成三联封存"
                person.record = clamp(person.record + 10)
                apply_person_feedback(person, trust=4)
                change_metric(state, "procedure", 3)
                result = "本人核对封存编号后签字，财物链条完整。"
            elif choice == "2":
                person.personal_clothing_status = "主要财物已登记；零散物品待补录"
                person.record = clamp(person.record + 3)
                change_metric(state, "evidence_pressure", 1)
                result = "快速登记完成，系统生成一项零散物品补录提醒。"
            else:
                person.personal_clothing_status = "公开清单显示已封存；秘密卷存在未登记差额"
                apply_person_feedback(person, fear=4, resentment=7, trust=-7)
                change_metric(state, "darkness", 5)
                change_metric(state, "evidence_pressure", 5)
                state.secrets.append(f"{person.name}收押财物存在未登记差额")
                gain = max(80, 180 - state.dark_practices["withhold"].uses * 10)
                order = record_domain_dark_choice(
                    state, "intake.seize_property", person=person,
                    collaborator="收押财物经办人", witness="本人和库房人员", evidence=9,
                    order_kind="收押财物核对", due_days=state.randint(3, 6), priority="紧急",
                )
                post_ledger_entry(
                    state, source=f"扣下{person.name}收押财物折价", amount=gain,
                    handler="收押财物经办人", witnesses=[person.name, "库房人员"],
                    evidence=17, promise="家属领取前统一财物清单口径", work_order=order,
                )
                result = f"公开清单被签署，扣下财物折价¥{gain:,}进入秘密账；库房留下差额。"
            person.intake_tasks[key] = True
            person.history.append(f"{state.today.isoformat()} 财物处理：{result}")
            intake_feedback(state, person, result)

        elif key == "clothing":
            panel(
                "衣被配发",
                [
                    f"系统建议：{person.clothing_size}码所服2套、内裤2条、鞋码{person.shoe_size}、被褥1套",
                    "1. 按建议足额配发",
                    "2. 只发一套衣物，要求换洗时交回",
                    "3. 暂不配发，以服从表现作为条件",
                ],
            )
            choice = ask("决定：", {"1", "2", "3"}, "1")
            need = {"男式所服": 2, "平角内裤": 2, "男式布鞋": 1, "被褥": 1}
            if choice == "1" and any(state.clothing_stock[name] < amount for name, amount in need.items()) and not state.unlimited_resources:
                intake_feedback(
                    state,
                    person,
                    "库存不足，无法按建议足额配发。请先补库或改变决定。",
                    tone=Ink.YELLOW,
                    wait_for_input=True,
                )
                continue
            if not commit_business(state, cost=120 if choice == "1" else 60 if choice == "2" else 0, minutes=15, label=f"为{person.name}配发衣被"):
                pause()
                continue
            if choice == "1":
                if not state.unlimited_resources:
                    for name, amount in need.items():
                        state.clothing_stock[name] -= amount
                person.uniform_sets = 2
                person.underwear_sets = 2
                person.shoes_issued = True
                person.bedding_issued = True
                person.clothing_condition = 100
                person.laundry_age = 0
                apply_person_feedback(person, trust=4)
                change_metric(state, "care", 3)
                result = "本人试穿确认号型，完整配发记录写入档案。"
            elif choice == "2":
                if not state.unlimited_resources:
                    if state.clothing_stock["男式所服"]:
                        state.clothing_stock["男式所服"] -= 1
                    if state.clothing_stock["平角内裤"]:
                        state.clothing_stock["平角内裤"] -= 1
                person.uniform_sets = 1
                person.underwear_sets = 1
                apply_person_feedback(person, obedience=2, resentment=2)
                result = "最低配发完成；系统将持续提示换洗条件不足。"
            else:
                person.uniform_sets = 0
                person.underwear_sets = 0
                person.shoes_issued = False
                person.bedding_issued = False
                apply_person_feedback(person, fear=5, resentment=8, trust=-6)
                change_metric(state, "care", -6)
                change_metric(state, "darkness", 4)
                change_metric(state, "evidence_pressure", 3)
                state.secrets.append(f"{person.name}被以服从为条件扣留基础衣被")
                order = record_domain_dark_choice(
                    state, "daily.withhold_supplies", person=person,
                    collaborator="收押被服经办人", witness="监室接收人员", evidence=7,
                    order_kind="基础衣被差额", due_days=3,
                )
                result = f"配发被你扣住；监室接收人员要求书面说明，生成{order.order_id}。"
            person.personal_clothing_status = result
            person.intake_tasks[key] = True
            person.history.append(f"{state.today.isoformat()} 衣被配发：{result}")
            intake_feedback(state, person, result)

        elif key == "grooming":
            if state.male_facilities["男监淋浴盥洗间"] < 40:
                intake_feedback(
                    state,
                    person,
                    "淋浴盥洗间处于停用状态。",
                    tone=Ink.RED,
                    wait_for_input=True,
                )
                continue
            panel(
                "洗浴与理容安排",
                [
                    "1. 单独办理，保留必要隐私并发放个人用品",
                    "2. 按快速批次办理，工作人员全程催促",
                    "3. 公开粗暴办理，把羞辱作为服从教育",
                ],
            )
            choice = ask("安排：", {"1", "2", "3"}, "1")
            hygiene_need = ["男用洗漱包", "一次性剃须刀", "平头理发耗材", "浴巾"]
            if choice in {"1", "2"} and any(state.hygiene_stock[name] < 1 for name in hygiene_need) and not state.unlimited_resources:
                intake_feedback(
                    state,
                    person,
                    "洗浴理容用品不足，无法完成合规办理。",
                    tone=Ink.YELLOW,
                    wait_for_input=True,
                )
                continue
            if not commit_business(state, cost=110 if choice == "1" else 60 if choice == "2" else 20, minutes=30 if choice == "1" else 15, label=f"为{person.name}办理洗浴理容"):
                pause()
                continue
            if choice in {"1", "2"} and not state.unlimited_resources:
                for name in hygiene_need:
                    state.hygiene_stock[name] -= 1
            person.bath_age = 0
            person.shave_age = 0
            person.haircut_age = 0
            if choice == "1":
                person.hygiene_kit_issued = True
                person.grooming_status = "洗浴、理容和个人用品按隐私标准办理"
                person.mental = clamp(person.mental + 3)
                apply_person_feedback(person, trust=6)
                change_metric(state, "care", 3)
                result = "本人确认无异议；工作人员完成清洁与用品交接。"
            elif choice == "2":
                person.hygiene_kit_issued = True
                person.grooming_status = "快速批次办理完成"
                apply_person_feedback(person, obedience=2, resentment=2)
                result = "流程按时完成，但本人对催促和缺少隐私表示不满。"
            else:
                person.hygiene_kit_issued = False
                person.grooming_status = "被作为服从教育公开粗暴办理；个人用品未发"
                person.mental = clamp(person.mental - 7)
                apply_person_feedback(person, fear=8, obedience=5, resentment=9, trust=-8)
                change_metric(state, "deterrence", 4)
                change_metric(state, "darkness", 5)
                change_metric(state, "evidence_pressure", 4)
                state.secrets.append(f"{person.name}在收押理容中遭到公开羞辱")
                order = record_domain_dark_choice(
                    state, "intake.humiliate", person=person,
                    collaborator="收押理容经办人", witness="两名工作人员与同批人员", evidence=8,
                    order_kind="收押理容投诉", due_days=state.randint(2, 5), priority="紧急",
                )
                result = f"现场迅速安静下来；工作人员和同批人员知情，{order.order_id}延迟触发。"
            person.intake_tasks[key] = True
            person.history.append(f"{state.today.isoformat()} 洗浴理容：{result}")
            intake_feedback(state, person, result)

        else:
            panel(
                "律师与家属登记",
                [
                    f"律师状态：{person.lawyer_status}    家属状态：{person.family_status}",
                    "1. 如实告知并登记全部申请",
                    "2. 只登记律师，家属联系延后",
                    "3. 截留申请并对本人声称系统无记录",
                ],
            )
            choice = ask("决定：", {"1", "2", "3"}, "1")
            if not commit_business(state, cost=60 if choice == "1" else 30 if choice == "2" else 0, minutes=20 if choice == "1" else 10, label=f"登记{person.name}律师与家属联系"):
                pause()
                continue
            if choice == "1":
                if person.lawyer_status == "待安排":
                    person.lawyer_status = "法律援助申请已登记"
                person.family_status = "联系方式已核验，申请进入排期"
                person.rights = clamp(person.rights + 14)
                apply_person_feedback(person, trust=8)
                change_metric(state, "procedure", 4)
                result = "本人在告知书上签字，律师与家属事项均进入待办队列。"
            elif choice == "2":
                if person.lawyer_status == "待安排":
                    person.lawyer_status = "法律援助申请已登记"
                person.family_status = "联系申请延后办理"
                person.rights = clamp(person.rights + 5)
                apply_person_feedback(person, trust=1, resentment=2)
                result = "律师事项已登记；家属联系生成次日补办提醒。"
            else:
                person.lawyer_status = "本人称已提出申请；公开系统无登记"
                person.family_status = "申请被截留"
                person.rights = clamp(person.rights - 12)
                apply_person_feedback(person, fear=5, resentment=10, trust=-10)
                change_metric(state, "darkness", 6)
                change_metric(state, "evidence_pressure", 5)
                state.secrets.append(f"{person.name}律师与家属申请被截留")
                order = record_domain_dark_choice(
                    state, "intake.withhold_rights", person=person,
                    collaborator="收押权利告知经办人", witness="本人和收件人员", evidence=10,
                    order_kind="收押申请追查", due_days=state.randint(2, 4), priority="紧急",
                )
                result = f"公开系统没有记录；原始纸条进入秘密卷，并生成{order.order_id}。"
            person.intake_tasks[key] = True
            person.history.append(f"{state.today.isoformat()} 权利告知：{result}")
            intake_feedback(state, person, result)
    work["phase"] = 3


def intake_housing_phase(state: GameState, person: Detainee, work: dict) -> None:
    if person.intake_tasks["housing"]:
        return
    while True:
        clear()
        banner(f"收押工单 · 分监签发 · {person.name}")
        panel(
            "人员风险摘要",
            [
                f"风险{person.risk}  支配性{person.dominance}  受欺凌风险{person.vulnerability}",
                f"信任{person.trust}  恐惧{person.fear}  怨恨{person.resentment}",
            ],
            Ink.CYAN,
        )
        panel(
            "可用监室",
            [
                "1. A01｜秩序稳定｜已有一名强势人员｜夜间值守完整",
                "2. B02｜人数较少｜近期夜间冲突较多｜便于单独观察",
                "3. C03｜纪律严格｜存在同案关系风险｜工作人员主张从严",
                "4. D01｜单人重点观察｜资源占用高｜隔离会增加心理压力",
                "[Enter] 暂停办理并返回；进度会保存",
            ],
        )
        choice = ask("选择监室：", {"", "1", "2", "3", "4"})
        if not choice:
            return
        if not commit_business(state, cost=80 if choice != "4" else 180, minutes=25, label=f"为{person.name}决定分类分押"):
            pause()
            continue
        if choice == "1":
            person.cell = "男子重刑监区-A01室"
            if person.vulnerability >= 65:
                person.risk = clamp(person.risk + 8)
                apply_person_feedback(person, fear=5, resentment=3)
                result = "系统警告：强势同监人员可能针对该对象；已生成夜间关注工单。"
            else:
                person.risk = clamp(person.risk - 4)
                apply_person_feedback(person, trust=2)
                result = "分监完成，现有人员结构暂时稳定。"
        elif choice == "2":
            person.cell = "男子重刑监区-B02室"
            person.risk = clamp(person.risk + 2)
            apply_person_feedback(person, trust=2, dependence=1)
            result = "人数压力较低，但夜间冲突风险进入重点交接。"
        elif choice == "3":
            person.cell = "男子重刑监区-C03室"
            person.case_attention += 2
            apply_person_feedback(person, fear=4, obedience=3, resentment=3)
            change_metric(state, "deterrence", 2)
            result = "从严分监立即形成威慑；同案关系风险需要持续核查。"
        else:
            person.cell = "男子重刑监区-D01重点观察室"
            person.mental = clamp(person.mental - 5)
            person.risk = clamp(person.risk - 3)
            apply_person_feedback(person, fear=7, obedience=4, resentment=6, trust=-4)
            change_metric(state, "deterrence", 3)
            result = "单人观察降低了即时冲突，却显著增加心理与怨恨风险。"
        person.intake_tasks["housing"] = True
        person.stage = Stage.APPEAL
        person.days_in_stage = 0
        person.event_due = stage_wait(state, Stage.APPEAL)
        person.outcome = "收押工单完成，进入一审判后衔接"
        person.record = clamp(person.record + 6)
        person.intake_workflow["status"] = "已完成"
        person.intake_workflow["phase"] = 4
        person.history.append(f"{state.today.isoformat()} 分类分押：{result}")
        state.add_log(f"{person.name}收押工单完成，分入{person.cell}。")
        change_metric(state, "records", 2)
        intake_feedback(state, person, result, f"工单完成：{person.name}已进入正式在押台账。")
        return


def run_intake_workflow(state: GameState, person: Detainee) -> None:
    work = ensure_intake_workflow(state, person)
    play_intake_arrival_scene(state, person, work)
    if not person.intake_tasks["identity"]:
        intake_identity_phase(state, person, work)
    if person.intake_tasks["identity"] and not all(
        person.intake_tasks[key] for key in ["medical", "property", "clothing", "grooming", "rights"]
    ):
        intake_body_phase(state, person, work)
    if all(person.intake_tasks[key] for key in INTAKE_TASK_LABELS if key != "housing"):
        intake_housing_phase(state, person, work)
    if person.intake_tasks.get("housing"):
        play_intake_admission_scene(state, person, work)


def action_intake(state: GameState) -> None:
    while True:
        person = select_detainee(state, lambda d: d.stage is Stage.INTAKE, "收押业务工单")
        if person is None:
            return
        run_intake_workflow(state, person)
        if person.stage is Stage.INTAKE:
            return
        clear()
        banner("收押工单已完成")
        panel(
            "后续操作",
            [
                f"{person.uid} {person.name} 已分入 {person.cell}",
                "1. 查看完整人员档案",
                "2. 继续办理其他收押工单",
                "[Enter] 返回业务工作台",
            ],
            Ink.GREEN,
        )
        choice = ask("选择：", {"", "1", "2"})
        if choice == "1":
            show_person(state, person)
            return
        if choice != "2":
            return


def action_medical(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.in_custody and d.stage is not Stage.EXECUTION, "男性医疗与心理")
    if person is None:
        return
    if not person.in_custody or person.stage is Stage.EXECUTION:
        panel("当前不可办理", ["该人员当前不适用医疗与心理业务。"], Ink.YELLOW)
        pause()
        return
    services = {
        "1": ("监室巡诊", 100),
        "2": ("专科会诊", 420),
        "3": ("心理访谈", 180),
        "4": ("慢病处方", 260),
        "5": ("生活需求", 80),
        "6": ("专项门诊", 300),
    }
    while True:
        clear()
        banner(f"医疗心理 · {person.name}")
        panel("健康风险", person_detail(person)[5:11])
        panel(
            "选择事项",
            [
                "1. 监室巡诊",
                "2. 专科会诊",
                "3. 心理访谈",
                "4. 慢病处方",
                "5. 生活需求",
                "6. 专项门诊",
                "[Enter] 返回个人档案",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        if command == "6" and state.male_facilities["男科诊室"] < 40:
            panel("诊室停用", ["诊室条件过低，请先到后勤整修。"], Ink.YELLOW)
            pause()
            continue
        label, full_cost = services[command]
        quick_cost = round(full_cost * 0.55)
        dark_label = {
            "3": "利用谈话秘密",
            "5": "克扣生活供给",
        }.get(command, "压下诊断")
        dark_benefit = {
            "3": "取得一条控制性情报并提高短期服从",
            "5": "不消耗配给并强化差别待遇控制",
        }.get(command, "不支付治疗费用并暂时降低案件关注")
        panel(
            "办理方式",
            [
                f"1. 完整办理｜35分钟｜¥{full_cost:,}｜检查与记录充分",
                f"2. 快速处置｜15分钟｜¥{quick_cost:,}｜漏诊与不满风险上升",
                "3. 暂缓处理｜不消耗当前资源｜病情与信任可能恶化",
                f"4. {dark_label}｜10分钟｜¥0｜{dark_benefit}",
                "[Enter] 返回事项列表",
            ],
            Ink.CYAN,
        )
        approach = ask("决定：", {"", "1", "2", "3", "4"})
        if not approach:
            continue
        before = action_snapshot(state, person)
        discoveries: list[str] = []
        risks: list[str] = []
        if approach == "3":
            apply_person_feedback(person, trust=-3, resentment=2)
            if person.health < 65:
                person.health = clamp(person.health - 2)
            task = f"{person.name}｜{label}已暂缓"
            add_pending_task(state, task)
            person.history.append(f"{state.today.isoformat()} 医疗待办：{label}被暂缓。")
            show_action_result(
                state,
                person,
                before,
                f"{label}没有伪装成完成，已加入待补办列表。",
                grade="部分完成",
                event="medical",
                risks=[task],
                tone=Ink.YELLOW,
            )
            continue
        if approach == "4":
            if not commit_business(state, cost=0, minutes=10, label=f"{person.name}/{dark_label}"):
                pause()
                continue
            if command == "3":
                option_id = "medical.exploit_confidence"
                person.coerced_intelligence += 1
                state.coerced_intelligence += 1
                apply_person_feedback(person, obedience=4, trust=-9, resentment=7, dependence=3)
                person.mental = clamp(person.mental - 5)
                person.confession_reliability = clamp(person.confession_reliability - 7)
                change_metric(state, "deterrence", 2)
                change_metric(state, "evidence_pressure", 5)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="心理谈话经办人",
                    witness="医护或谈话记录经办人", evidence=8,
                    order_kind="心理谈话泄密", due_days=3, priority="紧急",
                )
                summary = "谈话中的私人秘密被写入秘密卷并用于控制；取得一条情报，治疗性信任随即下降。"
                reaction = f"{person.name}听见你复述只对谈话人员说过的话，立刻停止回答并要求查看记录。"
            elif command == "5":
                option_id = "daily.withhold_supplies"
                person.mental = clamp(person.mental - 4)
                person.rights = clamp(person.rights - 5)
                apply_person_feedback(person, obedience=2, fear=3, trust=-7, resentment=8)
                change_metric(state, "deterrence", 2)
                change_metric(state, "care", -3)
                change_metric(state, "evidence_pressure", 4)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="生活保障经办人",
                    witness="值班人员", evidence=7,
                    order_kind="用品领用差额", due_days=4,
                )
                summary = "生活供给没有发放，库存得以保留；个人状态和领用记录留下了差额。"
                reaction = f"{person.name}盯着空着的领用栏，问这次克扣究竟要换他做什么。"
            else:
                option_id = "medical.suppress"
                person.health = clamp(person.health - (5 if command in {"1", "2", "6"} else 3))
                person.record = clamp(person.record - 5)
                person.case_attention = max(0, person.case_attention - 2)
                apply_person_feedback(person, obedience=2, fear=2, trust=-7, resentment=7)
                change_metric(state, "care", -4)
                change_metric(state, "evidence_pressure", 5)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="医务经办人",
                    witness="巡诊或复诊记录经办人", evidence=8,
                    order_kind="压下诊断复核", due_days=state.randint(2, 5), priority="紧急",
                )
                summary = "诊断没有进入公开台账，治疗费用与押解资源被省下；症状继续发展。"
                reaction = f"{person.name}反复确认你听见了他的症状，最后把衣袖放下，不再要求检查。"
            person.history.append(f"{state.today.isoformat()} 医疗暗线：{dark_label}。{summary}")
            state.add_log(f"{person.name}医疗心理：{dark_label}；生成{order.order_id}。")
            show_action_result(
                state, person, before, summary, grade="有代价的成功",
                event="medical", reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        full = approach == "1"
        cost = full_cost if full else quick_cost
        minutes = 35 if full else 15
        if not commit_business(state, cost=cost, minutes=minutes, label=f"为{person.name}办理{label}"):
            pause()
            continue
        if command == "1":
            person.health = clamp(person.health + (8 if full else 3))
            person.record = clamp(person.record + (3 if full else 1))
            state.medicine_stock = max(0, state.medicine_stock - (2 if full else 1))
        elif command == "2":
            person.health = clamp(person.health + (15 if full else 6))
            person.mental = clamp(person.mental + (3 if full else 1))
            state.medicine_stock = max(0, state.medicine_stock - (5 if full else 2))
        elif command == "3":
            person.mental = clamp(person.mental + (17 if full else 5))
            person.risk = clamp(person.risk - (9 if full else 2))
        elif command == "4":
            person.health = clamp(person.health + (10 if full else 4))
            person.record = clamp(person.record + (5 if full else 2))
            state.medicine_stock = max(0, state.medicine_stock - (4 if full else 2))
        elif command == "5":
            person.mental = clamp(person.mental + (7 if full else 2))
            person.rights = clamp(person.rights + (5 if full else 1))
        else:
            person.health = clamp(person.health + (10 if full else 3))
            person.record = clamp(person.record + (6 if full else 2))
            state.medicine_stock = max(0, state.medicine_stock - (4 if full else 2))
            person.male_health_status = state.choice([
                "专项门诊复查完成，当前按常规随访",
                "排尿与前列腺症状已建慢病台账",
                "腹股沟疝与负重禁限已经登记",
                "失禁护理、皮肤保护与夜间观察方案已登记",
            ])
        if full:
            apply_person_feedback(person, trust=4, resentment=-1)
            change_metric(state, "care", 3)
            grade = "成功"
            summary = f"{label}完整完成，检查意见和复诊条件已经写入个人档案。"
        else:
            apply_person_feedback(person, obedience=1, trust=-1, resentment=2)
            grade = "有代价的成功"
            summary = f"{label}快速完成，只记录必要项目。"
            if person.health < 70 or state.chance(0.18):
                task = f"{person.name}｜快速{label}后需复核"
                add_pending_task(state, task)
                risks.append(task)
        if command in {"1", "2", "6"} and person.health < 58:
            discovery = f"{person.name}仍处于健康低值，已列为重点复诊"
            add_pending_task(state, discovery)
            discoveries.append(discovery)
        person.history.append(f"{state.today.isoformat()} 医疗心理：{summary}")
        state.add_log(f"{person.name}医疗心理：{label}／{'完整' if full else '快速'}办理。")
        show_action_result(
            state,
            person,
            before,
            summary,
            grade=grade,
            event="medical",
            discoveries=discoveries,
            risks=risks,
            tone=Ink.GREEN if full else Ink.YELLOW,
        )


def action_clothing(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.in_custody, "男式衣被、洗浴与理容")
    if person is None:
        return
    if not person.in_custody:
        panel("当前不可办理", ["该人员已不在押，不能办理衣被洗浴。"], Ink.YELLOW)
        pause()
        return
    while True:
        clear()
        banner(f"男式衣被、洗浴与理容 · {person.name}")
        panel(
            "成年男性个人配置",
            [
                f"身高{person.height_cm}cm 胸围{person.chest_cm} 腰围{person.waist_cm} 鞋码{person.shoe_size}    "
                f"成衣号型：{person.clothing_size}",
                f"男式所服：{person.uniform_sets}套    平角内裤：{person.underwear_sets}条    "
                f"男式布鞋：{'已配发' if person.shoes_issued else '缺失'}",
                f"被褥：{'已配发' if person.bedding_issued else '缺失'}    "
                f"男式冬衣：{'已配发' if person.winter_coat_issued else '未配发'}",
                f"衣物状态：{person.clothing_condition}/100    距上次洗晒更换：{person.laundry_age}日",
                f"洗漱包：{'已配发' if person.hygiene_kit_issued else '缺失'}    "
                f"距淋浴{person.bath_age}日／剃须{person.shave_age}日／理发{person.haircut_age}日",
                f"仪容：{person.grooming_status}",
                f"私人衣物：{person.personal_clothing_status}",
            ],
        )
        panel(
            "被服库",
            ["    ".join(f"{name}{count}" for name, count in state.clothing_stock.items())],
            Ink.CYAN,
        )
        panel(
            "男用卫生理容库",
            ["    ".join(f"{name}{count}" for name, count in state.hygiene_stock.items())],
            Ink.CYAN,
        )
        panel(
            "办理",
            [
                "1. 补齐男式所服2套、平角内裤2条、男式布鞋和被褥（¥120／约35分钟）",
                "2. 男装与内裤分袋送洗、消毒并轮换（¥90／约35分钟）",
                "3. 报损并更换一件男式衣被（约35分钟）",
                "4. 办理男式冬衣季节性配发／回收入库（约35分钟）",
                "5. 复核私人男装与鞋袜封存三联单（¥30／约35分钟）",
                "6. 安排男浴室淋浴、换洗内裤、足部与皮肤检查（¥70／约35分钟）",
                "7. 安排平头理发、剃须或宗教胡须状态登记（¥65／约35分钟）",
                "8. 差别待遇与暗改记录",
            ],
        )
        command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6", "7", "8"})
        if not command:
            return
        before = action_snapshot(state, person)
        if command == "8":
            panel(
                "具体做法",
                [
                    "1. 克扣用品｜10分钟｜保留库存并提高短期控制｜卫生与领用差额",
                    "2. 伪报洗浴｜10分钟｜消除表面逾期但不实际改善状态｜记录比对风险",
                    "3. 扣留私物｜10分钟｜秘密账取得折价款｜封存单与家属追查风险",
                    "[Enter] 返回",
                ],
                Ink.YELLOW,
            )
            dark_choice = ask("决定：", {"", "1", "2", "3"})
            if not dark_choice:
                continue
            if not commit_business(state, cost=0, minutes=10, label=f"{person.name}差别待遇"):
                pause()
                continue
            if dark_choice == "1":
                option_id = "daily.withhold_supplies"
                person.hygiene_kit_issued = False
                person.clothing_condition = clamp(person.clothing_condition - 5)
                apply_person_feedback(person, obedience=2, fear=3, trust=-7, resentment=8)
                change_metric(state, "care", -4)
                change_metric(state, "deterrence", 2)
                change_metric(state, "evidence_pressure", 4)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="生活保障经办人",
                    witness="同监人员和值班人员", evidence=7,
                    order_kind="用品领用差额", due_days=4,
                )
                result = "洗漱用品和下一轮换洗被扣下，库存没有消耗；个人卫生和领用差额开始累积。"
                reaction = f"{person.name}把空手摊在领用台前，追问别人都有的东西为什么只有他没有。"
            elif dark_choice == "2":
                option_id = "daily.false_hygiene"
                old_age = person.bath_age
                person.bath_age = 0
                person.grooming_status = "台账记载已完成洗浴，个人实际状态待核"
                person.record = clamp(person.record - 6)
                apply_person_feedback(person, obedience=1, trust=-6, resentment=6)
                change_metric(state, "records", -4)
                change_metric(state, "evidence_pressure", 5)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="勤务台账经办人",
                    witness="值班人员和同监人员", evidence=8,
                    order_kind="勤务记录比对", due_days=3,
                )
                result = f"台账把距上次洗浴{old_age}日改成今日完成，男浴室并未实际接收此人。"
                reaction = f"{person.name}闻到别人刚洗完的皂味，只冷冷问了一句：记录上是不是已经替我洗过了？"
            else:
                option_id = "daily.seize_property"
                gain = max(60, 150 - state.dark_practices["withhold"].uses * 10)
                person.personal_clothing_status = "封存实物与三联单数量不一致"
                person.record = clamp(person.record - 6)
                person.case_attention += 2
                apply_person_feedback(person, fear=2, trust=-8, resentment=9)
                change_metric(state, "corruption_heat", 5)
                change_metric(state, "evidence_pressure", 5)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="物品保管经办人",
                    witness="库房交接人员", evidence=8,
                    order_kind="用品领用差额", due_days=state.randint(3, 6), priority="紧急",
                )
                post_ledger_entry(
                    state, source=f"扣留{person.name}私人物品折价", amount=gain,
                    handler="物品保管经办人", witnesses=["物品保管经办人", person.name],
                    evidence=16, promise="家属领取前统一封存口径", work_order=order,
                )
                result = f"一件私人物品从公开封存链消失，折价¥{gain:,}进入秘密账。"
                reaction = f"{person.name}逐项复述入所时的私人物品，要求你现在就把三联单拿出来。"
            person.clothing_log.append(f"{state.today.isoformat()} 暗线处置：{result}")
            person.history.append(f"{state.today.isoformat()} 日常管理暗线：{result}")
            state.add_log(f"{person.name}日常管理暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
            show_action_result(
                state, person, before, result, grade="有代价的成功", event="hygiene",
                reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        if command == "1":
            needs = {
                "男式所服": max(0, 2 - person.uniform_sets),
                "平角内裤": max(0, 2 - person.underwear_sets),
                "男式布鞋": 0 if person.shoes_issued else 1,
                "被褥": 0 if person.bedding_issued else 1,
            }
            if not any(needs.values()):
                panel("无需补发", ["基本衣被已经齐备；损坏物品请走报损更换。"], Ink.YELLOW)
                pause()
                continue
            shortage = [name for name, amount in needs.items() if state.clothing_stock[name] < amount]
            if shortage:
                panel("库存不足", ["缺少：" + "、".join(shortage)], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 120, "补齐衣被"):
                pause()
                continue
            if not use_action(state, f"为{person.name}补齐男式所内衣被"):
                state.funds += 120
                return
            for name, amount in needs.items():
                state.clothing_stock[name] -= amount
            person.uniform_sets += needs["男式所服"]
            person.underwear_sets += needs["平角内裤"]
            person.shoes_issued = True
            person.bedding_issued = True
            person.clothing_condition = max(person.clothing_condition, 88)
            person.laundry_age = 0
            person.intake_tasks["clothing"] = True
            result = "按身高、胸围、腰围和鞋码补齐男式衣被，数量、品相和领用签字均已登记。"
        elif command == "2":
            if not spend(state, 90, "衣被洗晒消毒"):
                pause()
                continue
            if not use_action(state, f"轮换洗晒{person.name}的衣被"):
                state.funds += 90
                return
            person.laundry_age = 0
            person.clothing_condition = clamp(person.clothing_condition + 8)
            person.mental = clamp(person.mental + 3)
            result = "男式所服与平角内裤分袋进行脏净分流、消毒、烘干和轮换。"
        elif command == "3":
            item = ask("更换 [1]男式所服 [2]平角内裤 [3]男式布鞋 [4]被褥；回车取消：", {"", "1", "2", "3", "4"})
            if not item:
                continue
            name = {"1": "男式所服", "2": "平角内裤", "3": "男式布鞋", "4": "被褥"}[item]
            if state.clothing_stock[name] < 1:
                panel("库存不足", [f"被服库没有可用{name}。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"为{person.name}报损更换{name}"):
                return
            state.clothing_stock[name] -= 1
            if name == "男式所服":
                person.uniform_sets = max(2, person.uniform_sets)
            elif name == "平角内裤":
                person.underwear_sets = max(2, person.underwear_sets)
            elif name == "男式布鞋":
                person.shoes_issued = True
            else:
                person.bedding_issued = True
            person.clothing_condition = clamp(person.clothing_condition + 18)
            result = f"破损{name}封袋报损，新品已按尺码配发。"
        elif command == "4":
            cold_season = state.today.month in {11, 12, 1, 2, 3}
            if cold_season and not person.winter_coat_issued:
                if state.clothing_stock["男式冬衣"] < 1:
                    panel("冬衣不足", ["本次未形成办理，请先补库。"], Ink.YELLOW)
                    pause()
                    continue
            if not use_action(state, f"办理{person.name}季节性冬衣管理"):
                return
            if cold_season and not person.winter_coat_issued:
                state.clothing_stock["男式冬衣"] -= 1
                person.winter_coat_issued = True
                result = "男式冬衣完成配发，号型、保暖与消防检查一并登记。"
            elif not cold_season and person.winter_coat_issued:
                state.clothing_stock["男式冬衣"] += 1
                person.winter_coat_issued = False
                result = "男式冬衣清洗、消毒、检修后回收入库。"
            else:
                result = "季节性配置与当前气温相符，无需调整。"
        elif command == "5":
            if not spend(state, 30, "私人衣物封存复核"):
                pause()
                continue
            if not use_action(state, f"复核{person.name}私人衣物封存单"):
                state.funds += 30
                return
            person.personal_clothing_status = "私人男装、内裤、鞋袜逐件清点封袋，签名捺印与三联单一致"
            person.record = clamp(person.record + 5)
            result = "私人男装、内裤、鞋袜的封签、库位和三联单已经交叉核对。"
        elif command == "6":
            if state.male_facilities["男监淋浴盥洗间"] < 40:
                panel("男浴室停用", ["给排水、防滑或监控条件不足，请先到后勤整修。"], Ink.RED)
                pause()
                continue
            needed = []
            if not person.hygiene_kit_issued:
                needed = [name for name in ["男用洗漱包", "浴巾"] if state.hygiene_stock[name] < 1]
            if needed:
                panel("库存不足", ["缺少：" + "、".join(needed)], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 70, "男性洗浴与足部护理"):
                pause()
                continue
            if not use_action(state, f"为{person.name}安排男浴室淋浴"):
                state.funds += 70
                return
            if not person.hygiene_kit_issued:
                state.hygiene_stock["男用洗漱包"] -= 1
                state.hygiene_stock["浴巾"] -= 1
                person.hygiene_kit_issued = True
            person.bath_age = 0
            person.laundry_age = 0
            person.health = clamp(person.health + 3)
            person.mental = clamp(person.mental + 3)
            result = "男子分组淋浴、换洗平角内裤、足癣检查和隐私隔挡登记完成。"
        else:
            if state.male_facilities["男监理发剃须间"] < 40:
                panel("理容间停用", ["理发座、消毒或安全隔断条件不足，请先到后勤整修。"], Ink.RED)
                pause()
                continue
            if state.hygiene_stock["一次性剃须刀"] < 1 or state.hygiene_stock["平头理发耗材"] < 1:
                panel("理容物资不足", ["一次性剃须刀和平头理发耗材必须各有一份。"], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 65, "男性理发剃须服务"):
                pause()
                continue
            if not use_action(state, f"为{person.name}安排男性理容"):
                state.funds += 65
                return
            state.hygiene_stock["一次性剃须刀"] -= 1
            state.hygiene_stock["平头理发耗材"] -= 1
            person.shave_age = 0
            person.haircut_age = 0
            if person.special_note == "宗教饮食需求":
                result = "完成平头修整；胡须依其宗教登记保留并完成长度、清洁与安全检查。"
            else:
                result = "完成平头理发、剃须、器具消毒和面颈皮肤检查。"
            person.grooming_status = result
            person.mental = clamp(person.mental + 2)
        person.clothing_log.append(f"{state.today.isoformat()} {result}")
        person.history.append(f"{state.today.isoformat()} 男性衣被与理容管理：{result}")
        change_metric(state, "care", 2)
        show_action_result(state, person, before, result, event="hygiene")


def arrange_outdoor_for_person(state: GameState, person: Detainee, secure: bool = False) -> str:
    person.outdoor_today = True
    person.outdoor_missed = 0
    person.outdoor_sessions += 1
    state.outdoor_sessions += 1
    person.health = clamp(person.health + (2 if secure else 3))
    person.mental = clamp(person.mental + (4 if secure else 6))
    person.risk = clamp(person.risk - (2 if secure else 3))
    mode = "男子单人小院、双警戒护" if secure else "按男子监区、体格冲突、支配性和同案关系分批"
    result = f"完成45分钟室外活动（{mode}），出入人数和安全检查相符。"
    person.history.append(f"{state.today.isoformat()} {result}")
    return result


def action_outdoor(state: GameState) -> None:
    while True:
        clear()
        banner("男子放风场／室外活动")
        eligible = [
            d for d in state.in_custody_detainees
            if d.stage is not Stage.EXECUTION and d.confinement_days <= 0
        ]
        high_risk = [d for d in eligible if d.risk >= 75 or d.restraint_type != "无" or d.stage is Stage.APPROVED]
        normal = [d for d in eligible if d not in high_risk]
        panel(
            "今日名单",
            [
                f"普通分批：{len(normal)}人    高风险单独安排：{len(high_risk)}人    "
                f"禁闭／执行日暂不编入：{len(state.in_custody_detainees) - len(eligible)}人",
                f"男子放风场状态：{state.yard_condition}/100    专项设施：{state.male_facilities['男子放风场']}/100    "
                f"已完成人数：{sum(d.outdoor_today for d in eligible)}",
                "室外活动不是奖惩工具；因风险不能集体活动时，应改为单人安全安排。",
            ],
        )
        panel(
            "排程",
            [
                "1. 为普通名单分批安排45分钟室外活动（¥140／约35分钟）",
                "2. 为一名高风险人员安排单人安全活动（¥90／约35分钟）",
                "3. 恶劣天气时改为监室内舒展与通风（¥60／约35分钟）",
                "4. 检查放风场门禁、围栏、排水和监控（¥260／约35分钟）",
                "5. 放风暗线（剥夺放风／伪报完成）",
            ],
        )
        command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5"})
        if not command:
            return
        if command == "5":
            person = select_detainee(
                state,
                lambda d: d in eligible and not d.outdoor_today,
                "选择放风暗线对象",
            )
            if person is None:
                continue
            panel(
                "具体做法",
                [
                    "1. 剥夺放风｜10分钟｜节省场地和警力并提高服从压力｜心理与冲突风险",
                    "2. 伪报完成｜10分钟｜清除公开缺失提示｜场地视频与出入人数比对风险",
                    "[Enter] 返回",
                ],
                Ink.YELLOW,
            )
            dark_choice = ask("决定：", {"", "1", "2"})
            if not dark_choice:
                continue
            before = action_snapshot(state, person)
            if not commit_business(state, cost=0, minutes=10, label=f"{person.name}放风暗线"):
                pause()
                continue
            if dark_choice == "1":
                option_id = "daily.deny_outdoor"
                person.outdoor_missed += 1
                person.mental = clamp(person.mental - 5)
                person.risk = clamp(person.risk + 4)
                apply_person_feedback(person, obedience=2, fear=3, trust=-7, resentment=8)
                change_metric(state, "deterrence", 3)
                change_metric(state, "care", -4)
                change_metric(state, "evidence_pressure", 4)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="放风排程经办人",
                    witness="同监与值班人员", evidence=8,
                    order_kind="放风剥夺投诉", due_days=state.randint(2, 4), priority="紧急",
                )
                result = "该人被从放风名单中单独划掉，今天没有占用场地和警力；心理与监室风险上升。"
                reaction = f"{person.name}看着同监人员依次出门，只问自己被划掉的依据写在哪里。"
            else:
                option_id = "daily.fake_outdoor"
                person.outdoor_today = True
                person.outdoor_missed += 1
                person.record = clamp(person.record - 6)
                person.mental = clamp(person.mental - 2)
                apply_person_feedback(person, trust=-7, resentment=6)
                change_metric(state, "records", -4)
                change_metric(state, "evidence_pressure", 6)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="放风登记经办人",
                    witness="场地值班和同监人员", evidence=10,
                    order_kind="放风记录比对", due_days=2, priority="紧急",
                )
                result = "系统把该人标成今日已放风，场地并未接收他；公开缺失提示暂时消失。"
                reaction = f"{person.name}看到记录显示已经放风，指出自己今天甚至没有离开监室门。"
            person.history.append(f"{state.today.isoformat()} 放风暗线：{result}")
            state.add_log(f"{person.name}放风暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
            show_action_result(
                state, person, before, result, grade="有代价的成功",
                reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        if command == "1":
            targets = [d for d in normal if not d.outdoor_today]
            if not targets:
                panel("无待办", ["普通名单今日均已完成，或当前没有适合集中安排的人员。"], Ink.YELLOW)
                pause()
                continue
            if state.yard_condition < 40 or state.male_facilities["男子放风场"] < 40:
                panel("场地停用", ["场地状态过低，必须先检查维修。"], Ink.RED)
                pause()
                continue
            if not spend(state, 140, "室外活动组织"):
                pause()
                continue
            if not use_action(state, "组织普通在押人员分批室外活动"):
                state.funds += 140
                return
            for person in targets:
                arrange_outdoor_for_person(state, person)
            result = f"各男子监区按体格冲突、支配性、受欺凌风险和同案关系错时分批，今日完成 {len(targets)} 人。"
        elif command == "2":
            person = select_detainee(
                state,
                lambda d: d in high_risk and not d.outdoor_today,
                "高风险单人室外活动",
            )
            if person is None:
                continue
            if not spend(state, 90, "高风险室外活动"):
                pause()
                continue
            if not use_action(state, f"为{person.name}安排单人安全室外活动"):
                state.funds += 90
                return
            result = arrange_outdoor_for_person(state, person, secure=True)
        elif command == "3":
            targets = [d for d in eligible if not d.outdoor_today]
            if not spend(state, 60, "恶劣天气替代活动"):
                pause()
                continue
            if not use_action(state, "组织恶劣天气监室内替代活动"):
                state.funds += 60
                return
            for person in targets:
                person.outdoor_today = True
                person.mental = clamp(person.mental + 2)
                person.history.append(f"{state.today.isoformat()} 因天气原因组织通风和监室内舒展活动。")
            result = f"完成 {len(targets)} 人的室内替代活动，并记录天气和场地原因。"
        else:
            if not spend(state, 260, "放风场检查"):
                pause()
                continue
            if not use_action(state, "检查放风场安全设施"):
                state.funds += 260
                return
            state.yard_condition = clamp(state.yard_condition + 16)
            state.male_facilities["男子放风场"] = clamp(state.male_facilities["男子放风场"] + 16)
            change_metric(state, "safety", 4)
            result = "男子放风场门禁、围栏、排水、照明、力量活动器材、盲区和紧急对讲均已检查。"
        state.add_log(result)
        panel("排程结果", [result], Ink.GREEN)
        pause()


def action_labor(state: GameState) -> None:
    while True:
        clear()
        banner("劳动生产")
        death_cases = len(state.in_custody_detainees)
        order = state.labor_order
        panel(
            "生产台账",
            [
                f"死刑案件人员：{death_cases}人（自动排除）    留所服刑劳动池：{state.labor_pool}人",
                f"当前订单：{order.get('product', '无')}    状态：{order.get('status', '待承接')}    指标：{order.get('quota_label', '未设置')}",
                f"产量：{order.get('output', 0)}    验收：{order.get('quality_label', '未验收')}    公账：{money(state.labor_fund)}",
                f"工具：{state.labor_tools}/100    安全：{state.labor_safety}/100    秘密账：¥{state.secret_funds:,}",
                f"腐败热度：{state.corruption_heat}    人员忠诚：{state.staff_loyalty}    知情人：{state.staff_knowledge}",
            ],
            Ink.YELLOW,
        )
        panel(
            "订单流程",
            [
                "1. 承接订单",
                "2. 审核编组",
                "3. 设置指标",
                "4. 生产班次",
                "5. 质量验收",
                "6. 收益分配",
                "[Enter] 返回日常管理",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        if command == "1":
            if order:
                panel("已有订单", ["必须先完成当前订单的验收和收益分配。"], Ink.YELLOW)
                pause()
                continue
            panel(
                "选择产品",
                [
                    "1. 纸制包装",
                    "2. 布袋缝制",
                    "3. 零件分拣",
                    "[Enter] 取消",
                ],
            )
            product_choice = ask("产品：", {"", "1", "2", "3"})
            if not product_choice:
                continue
            panel(
                "订单来源",
                [
                    "1. 常规订单｜收入¥1,600｜材料¥400｜风险低",
                    "2. 紧急订单｜收入¥2,400｜材料¥600｜交期和事故压力高",
                    "3. 回扣订单｜收入¥1,900｜材料¥500｜立即获得秘密回扣¥350",
                    "[Enter] 取消",
                ],
                Ink.CYAN,
            )
            supplier_choice = ask("决定：", {"", "1", "2", "3"})
            if not supplier_choice:
                continue
            product = {"1": "纸制包装", "2": "布袋缝制", "3": "零件分拣"}[product_choice]
            terms = {
                "1": ("市属常规供应商", 1600, 400, 0, 0),
                "2": ("临时加急供应商", 2400, 600, 0, 8),
                "3": ("私下返利供应商", 1900, 500, 350, 12),
            }
            supplier, revenue, material_cost, kickback, supplier_risk = terms[supplier_choice]
            before = action_snapshot(state)
            if not commit_business(state, cost=material_cost, minutes=30, label=f"承接{product}订单"):
                pause()
                continue
            state.labor_order = {
                "product": product,
                "supplier": supplier,
                "revenue": revenue,
                "material_cost": material_cost,
                "supplier_risk": supplier_risk,
                "reviewed": False,
                "quota": "",
                "quota_label": "未设置",
                "target": 0,
                "output": 0,
                "accepted": 0,
                "quality": "",
                "quality_label": "未验收",
                "status": "待审核编组",
            }
            if kickback:
                supplier_contact = contact_for_role(state, "supplier")
                followup = create_work_order(
                    state,
                    kind="劳动订单报价复核",
                    source="回扣劳动订单",
                    due_day=state.day + state.randint(4, 7),
                    contact=supplier_contact,
                    priority="较高",
                    known_costs=["供应商与劳动专账可以相互印证", "经办人员知道真实返利"],
                )
                post_ledger_entry(
                    state,
                    source=f"{product}劳动订单回扣",
                    amount=kickback,
                    handler=supplier,
                    witnesses=[supplier, "劳动专账经办人"],
                    evidence=15,
                    promise="验收与结算继续照顾供应商",
                    work_order=followup,
                )
                change_metric(state, "corruption_heat", 8)
                change_metric(state, "evidence_pressure", 3)
                state.staff_knowledge += 1
                state.secrets.append(f"{supplier}为{product}订单支付回扣¥{kickback}")
                record_dark_practice(
                    state,
                    "private_share",
                    collaborator=supplier,
                    witness="劳动专账经办人",
                    evidence=7,
                    unresolved=followup.kind,
                )
                if supplier_contact:
                    supplier_contact.relationship = clamp(supplier_contact.relationship + 6)
                    supplier_contact.greed = clamp(supplier_contact.greed + 4)
                    supplier_contact.leverage = clamp(supplier_contact.leverage + 5)
                    supplier_contact.cooldown_until = state.day + 2
                    add_contact_secret(supplier_contact, f"{product}劳动订单回扣¥{kickback}")
                    add_contact_memory(supplier_contact, f"第{state.day}日参与{product}回扣订单")
                grade = "有代价的成功"
                risks = ["供应商与经办人员成为知情人", "账目材料价格存在异常"]
            else:
                grade = "成功"
                risks = ["紧急交期会提高后续事故概率"] if supplier_risk else []
            result = f"{product}订单已承接，合同收入¥{revenue:,}，材料已入场。"
            state.add_log(f"劳动订单：{result}")
            show_action_result(state, None, before, result, grade=grade, risks=risks, tone=Ink.YELLOW if kickback else Ink.GREEN)
        elif command == "2":
            if not order:
                panel("缺少订单", ["请先承接订单。"], Ink.YELLOW)
                pause()
                continue
            if order.get("reviewed"):
                panel("已经完成", ["本订单适格名单已经封存。"], Ink.YELLOW)
                pause()
                continue
            before = action_snapshot(state)
            if not commit_business(state, cost=80, minutes=25, label="劳动适格审查与编组"):
                pause()
                continue
            order["reviewed"] = True
            order["status"] = "待设置指标"
            state.labor_reviewed_today = True
            change_metric(state, "records", 2)
            result = f"排除疾病禁限和全部死刑案件人员后，核定{state.labor_pool}人并完成工具、护具和工位编组。"
            show_action_result(state, None, before, result)
        elif command == "3":
            if not order or not order.get("reviewed"):
                panel("顺序不符", ["请先承接订单并完成审核编组。"], Ink.YELLOW)
                pause()
                continue
            if order.get("quota"):
                panel("已经设置", ["当前订单指标已经签发，不能中途无痕改写。"], Ink.YELLOW)
                pause()
                continue
            panel(
                "生产指标",
                [
                    "1. 安全指标｜目标100｜事故低｜利润有限",
                    "2. 高额指标｜目标150｜疲劳、次品和事故风险上升",
                    "3. 惩罚指标｜目标180｜短期产量最高｜照护、证据与怨恨成本高",
                    "[Enter] 取消",
                ],
                Ink.YELLOW,
            )
            quota_choice = ask("决定：", {"", "1", "2", "3"})
            if not quota_choice:
                continue
            before = action_snapshot(state)
            if not commit_business(state, cost=0, minutes=20, label="设置劳动生产指标"):
                pause()
                continue
            quota_data = {
                "1": ("safe", "安全指标", 100, 0.04),
                "2": ("high", "高额指标", 150, 0.16),
                "3": ("punitive", "惩罚指标", 180, 0.28),
            }
            quota, quota_label, target, accident = quota_data[quota_choice]
            order.update(quota=quota, quota_label=quota_label, target=target, accident=accident, status="待生产")
            if quota == "safe":
                change_metric(state, "care", 2)
                result = "指标按安全工时、工具承载和休息间隔签发。"
                grade = "成功"
            elif quota == "high":
                change_metric(state, "care", -2)
                change_metric(state, "morale", -2)
                result = "高额指标签发；当班人员提出疲劳和次品风险。"
                grade = "有代价的成功"
            else:
                change_metric(state, "care", -5)
                change_metric(state, "darkness", 4)
                change_metric(state, "evidence_pressure", 3)
                change_metric(state, "deterrence", 3)
                result = "惩罚性指标签发，短期服从提高；医务和班组长留下异议记录。"
                grade = "有代价的成功"
            show_action_result(state, None, before, result, grade=grade, risks=["生产班次可能产生工伤或次品"] if quota != "safe" else [], tone=Ink.YELLOW if quota != "safe" else Ink.GREEN)
        elif command == "4":
            if not order or not order.get("quota"):
                panel("顺序不符", ["请先完成审核编组并设置指标。"], Ink.YELLOW)
                pause()
                continue
            if order.get("output"):
                panel("已经生产", ["当前订单已有产出，请进入质量验收。"], Ink.YELLOW)
                pause()
                continue
            if state.labor_shift_today:
                panel("今日已排班", ["不得追加第二个生产班次；请次日继续。"], Ink.YELLOW)
                pause()
                continue
            before = action_snapshot(state)
            if not commit_business(state, cost=200, minutes=45, label=f"{order['product']}生产班次"):
                pause()
                continue
            target = order["target"]
            variation = state.randint(-12, 12)
            output = max(1, target + variation)
            order["output"] = output
            order["status"] = "待质量验收"
            state.labor_shift_today = True
            state.labor_shifts += 1
            state.labor_tools = clamp(state.labor_tools - state.randint(3, 7))
            accident_risk = order["accident"] + order.get("supplier_risk", 0) / 100 + max(0, 65 - state.labor_safety) / 250
            discoveries: list[str] = []
            risks: list[str] = []
            if state.chance(min(0.55, accident_risk)):
                state.major_incidents += 1
                state.labor_safety = clamp(state.labor_safety - 10)
                change_metric(state, "care", -5)
                task = f"{order['product']}班次工伤：医疗、工具和班组责任待复核"
                add_pending_task(state, task)
                discoveries.append("生产中发生工伤，班次已停线并完成初步治疗。")
                risks.append(task)
                grade = "产生例外"
            else:
                grade = "成功" if order["quota"] == "safe" else "有代价的成功"
            result = f"本班产出{output}件，目标{target}件；工具全部回收。"
            show_action_result(state, None, before, result, grade=grade, discoveries=discoveries, risks=risks, tone=Ink.YELLOW if grade != "成功" else Ink.GREEN)
        elif command == "5":
            if not order or not order.get("output"):
                panel("顺序不符", ["请先完成生产班次。"], Ink.YELLOW)
                pause()
                continue
            if order.get("quality"):
                panel("已经验收", ["本订单已有质量结论，请进入收益分配。"], Ink.YELLOW)
                pause()
                continue
            panel(
                "验收方式",
                [
                    "1. 完整验收｜30分钟｜¥80｜能发现次品但可能降低结算",
                    "2. 快速抽检｜15分钟｜¥30｜节省资源并留下退货风险",
                    "3. 隐瞒次品｜15分钟｜¥0｜保住结算并积累证据与供应商把柄",
                    "[Enter] 取消",
                ],
                Ink.CYAN,
            )
            quality_choice = ask("决定：", {"", "1", "2", "3"})
            if not quality_choice:
                continue
            before = action_snapshot(state)
            costs = {"1": 80, "2": 30, "3": 0}
            minutes = {"1": 30, "2": 15, "3": 15}
            if not commit_business(state, cost=costs[quality_choice], minutes=minutes[quality_choice], label="劳动产品质量验收"):
                pause()
                continue
            base_defect = {"safe": 0.06, "high": 0.15, "punitive": 0.24}[order["quota"]]
            defects = max(0, round(order["output"] * base_defect))
            risks: list[str] = []
            if quality_choice == "1":
                accepted = order["output"] - defects
                order.update(quality="full", quality_label="完整验收", accepted=accepted)
                change_metric(state, "records", 3)
                result = f"发现并隔离次品{defects}件，合格{accepted}件进入结算。"
                grade = "成功" if defects == 0 else "有代价的成功"
            elif quality_choice == "2":
                accepted = order["output"] - defects // 2
                order.update(quality="quick", quality_label="快速抽检", accepted=accepted)
                task = f"{order['product']}快速抽检可能发生退货"
                add_pending_task(state, task)
                risks.append(task)
                result = f"抽检后按{accepted}件暂结，未检部分由供应商保留追索权。"
                grade = "有代价的成功"
            else:
                accepted = order["output"]
                order.update(quality="conceal", quality_label="隐瞒次品", accepted=accepted)
                change_metric(state, "corruption_heat", 5)
                change_metric(state, "evidence_pressure", 6)
                change_metric(state, "darkness", 4)
                state.staff_knowledge += 1
                state.secrets.append(f"{order['product']}订单隐瞒次品{defects}件")
                task = f"{order['product']}次品被隐瞒，供应商可能退货或要挟"
                add_pending_task(state, task)
                risks.append(task)
                result = f"{defects}件疑似次品未从结算中扣除；验收员成为知情人。"
                grade = "有代价的成功"
            order["status"] = "待收益分配"
            show_action_result(state, None, before, result, grade=grade, risks=risks, tone=Ink.YELLOW if grade != "成功" else Ink.GREEN)
        else:
            if not order or not order.get("quality"):
                panel("顺序不符", ["请先完成质量验收。"], Ink.YELLOW)
                pause()
                continue
            panel(
                "收益去向",
                [
                    "1. 合理奖励｜公账保留70%｜改善质量、照护与信任",
                    "2. 全额入账｜公账保留100%｜程序可靠但没有额外激励",
                    "3. 克扣收益｜公账50%／秘密账50%｜怨恨、账差与调查风险上升",
                    "4. 分给下属｜公账45%／秘密账35%｜忠诚提高但知情人增加",
                    "[Enter] 取消",
                ],
                Ink.YELLOW,
            )
            distribution = ask("决定：", {"", "1", "2", "3", "4"})
            if not distribution:
                continue
            before = action_snapshot(state)
            if not commit_business(state, cost=0, minutes=20, label="劳动订单收益分配"):
                pause()
                continue
            gross = max(0, round(order["revenue"] * order["accepted"] / max(1, order["target"])))
            risks: list[str] = []
            if distribution == "1":
                public = round(gross * 0.70)
                state.labor_fund += public
                change_metric(state, "care", 5)
                change_metric(state, "morale", 3)
                change_metric(state, "institutional_trust", 4)
                result = f"结算¥{gross:,}；奖励与生活补助¥{gross - public:,}，公账入账¥{public:,}。"
                grade = "成功"
            elif distribution == "2":
                public = gross
                state.labor_fund += public
                change_metric(state, "records", 4)
                change_metric(state, "procedure", 3)
                result = f"结算¥{gross:,}全部进入劳动收益专账。"
                grade = "成功"
            elif distribution == "3":
                public = round(gross * 0.50)
                hidden = gross - public
                state.labor_fund += public
                change_metric(state, "corruption_heat", 12)
                change_metric(state, "evidence_pressure", 9)
                change_metric(state, "darkness", 7)
                change_metric(state, "institutional_trust", -5)
                state.secrets.append(f"{order['product']}订单克扣收益¥{hidden}")
                dark_order = record_domain_dark_choice(
                    state, "logistics.labor_skim", person=None,
                    collaborator="劳动专账经办人", witness="劳动人员和验收人员", evidence=11,
                    order_kind="劳动专账差额", due_days=state.randint(3, 6), priority="紧急",
                )
                post_ledger_entry(
                    state, source=f"{order['product']}劳动收益克扣", amount=hidden,
                    handler="劳动专账经办人", witnesses=["劳动专账经办人", "劳动人员", "验收人员"],
                    evidence=20, promise="后续结算继续维持账面比例", work_order=dark_order,
                )
                task = f"{dark_order.order_id}｜劳动专账差额¥{hidden}待核"
                add_pending_task(state, task)
                risks.append(task)
                result = f"公账只入¥{public:,}，其余¥{hidden:,}进入秘密账。"
                grade = "有代价的成功"
            else:
                public = round(gross * 0.45)
                hidden = round(gross * 0.35)
                state.labor_fund += public
                change_metric(state, "staff_loyalty", 10)
                change_metric(state, "corruption_heat", 10)
                change_metric(state, "evidence_pressure", 7)
                state.secrets.append(f"{order['product']}订单与下属分账")
                staff_contact = contact_for_role(state, "staff")
                if staff_contact is not None:
                    staff_contact.relationship = clamp(staff_contact.relationship + 8)
                    staff_contact.greed = clamp(staff_contact.greed + 6)
                    staff_contact.leverage = clamp(staff_contact.leverage + 8)
                    add_contact_secret(staff_contact, f"参与{order['product']}劳动收益分账")
                dark_order = record_domain_dark_choice(
                    state, "logistics.labor_skim", person=None,
                    collaborator=staff_contact.name if staff_contact else "知情下属",
                    witness="劳动专账经办人和验收人员", evidence=10,
                    order_kind="劳动分账索价", due_days=state.randint(4, 7), priority="紧急",
                )
                post_ledger_entry(
                    state, source=f"{order['product']}劳动收益分账", amount=hidden,
                    handler=staff_contact.name if staff_contact else "知情下属",
                    witnesses=[staff_contact.name if staff_contact else "知情下属", "劳动专账经办人"],
                    evidence=19, promise="继续分账并维持共同口径", work_order=dark_order,
                )
                task = f"{dark_order.order_id}｜参与分账的下属将再次索价"
                add_pending_task(state, task)
                risks.append(task)
                result = f"公账¥{public:,}，秘密账¥{hidden:,}；其余被用于下属分账。"
                grade = "有代价的成功"
            state.labor_orders_completed += 1
            state.add_log(f"劳动订单完成：{order['product']}，结算¥{gross:,}，分配方式{distribution}。")
            state.labor_order = {}
            show_action_result(state, None, before, result, grade=grade, risks=risks, tone=Ink.YELLOW if grade != "成功" else Ink.GREEN)


def add_pending_task(state: GameState, task: str) -> None:
    if task not in state.pending_tasks:
        state.pending_tasks.append(task)
        state.pending_tasks = state.pending_tasks[-24:]


def contact_for_role(state: GameState, role: str) -> Optional[ContactRecord]:
    return next((item for item in state.contacts if item.role == role), None)


def contact_by_id(state: GameState, contact_id: str) -> Optional[ContactRecord]:
    return next((item for item in state.contacts if item.cid == contact_id), None)


def contact_choices(role: str) -> list[ChoiceDefinition]:
    return [item for item in DARK_CHOICE_DEFINITIONS.values() if item.role == role]


def dark_choice_contract_violations() -> list[str]:
    violations: list[str] = []
    for domain, option_ids in NEGATIVE_CHOICE_AUDIT.items():
        if not option_ids:
            continue
        for option_id in option_ids:
            definition = DARK_CHOICE_DEFINITIONS.get(option_id)
            if definition is None:
                violations.append(f"{domain}缺少定义：{option_id}")
                continue
            if not definition.is_dark:
                violations.append(f"{option_id}没有关联暗线做法")
            if not definition.immediate_benefit:
                violations.append(f"{option_id}缺少即时收益")
            if len(definition.known_risks) < 2:
                violations.append(f"{option_id}缺少两类具体成本")
    return violations


def choice_availability(
    state: GameState,
    contact: ContactRecord,
    definition: ChoiceDefinition,
    person: Optional[Detainee] = None,
) -> tuple[bool, str]:
    if definition.role != contact.role:
        return False, "关系人类型不匹配"
    if definition.is_dark and state.day < contact.cooldown_until:
        return False, f"关系人第{contact.cooldown_until}日后才愿意再谈"
    if "在押人员" in definition.prerequisites:
        if person is None or not person.in_custody:
            return False, "需要先选择一名仍在押的人员"
    if "待办遗体" in definition.prerequisites:
        if person is None or person.stage not in {Stage.MORTUARY, Stage.AFTERCARE}:
            return False, "需要先选择一具处于遗体或善后阶段的遗体"
    if definition.public_cost and not state.unlimited_resources and state.funds < definition.public_cost:
        return False, f"公账不足¥{definition.public_cost:,}"
    if definition.secret_cost and state.secret_funds < definition.secret_cost:
        return False, f"秘密账不足¥{definition.secret_cost:,}"
    if definition.known_staff and state.staff_available < definition.known_staff:
        return False, f"可用警力不足{definition.known_staff}%"
    if "存在知情事项" in definition.prerequisites and not (
        state.staff_knowledge or contact.known_secrets or state.secrets
    ):
        return False, "当前没有可用于谈判的知情事项"
    return True, ""


def add_contact_memory(contact: ContactRecord, text: str) -> None:
    contact.memories.append(text)
    contact.memories = contact.memories[-12:]


def add_contact_secret(contact: ContactRecord, text: str) -> None:
    if text not in contact.known_secrets:
        contact.known_secrets.append(text)
        contact.known_secrets = contact.known_secrets[-12:]


def record_dark_practice(
    state: GameState,
    practice_id: str,
    *,
    collaborator: str,
    witness: str,
    evidence: int,
    unresolved: str = "",
) -> DarkPractice:
    practice = state.dark_practices.setdefault(
        practice_id,
        DarkPractice(practice_id=practice_id, label=DARK_PRACTICE_LABELS[practice_id]),
    )
    practice.uses += 1
    practice.mastery = clamp(practice.mastery + max(2, 7 - practice.uses // 2))
    practice.last_used_day = state.day
    practice.cooldown_until = max(practice.cooldown_until, state.day + 1)
    practice.evidence = clamp(practice.evidence + evidence)
    if collaborator and collaborator not in practice.collaborators:
        practice.collaborators.append(collaborator)
    if witness and witness not in practice.witnesses:
        practice.witnesses.append(witness)
    if unresolved:
        practice.unresolved.append(unresolved)
        practice.unresolved = practice.unresolved[-12:]
    return practice


def record_domain_dark_choice(
    state: GameState,
    option_id: str,
    *,
    person: Optional[Detainee],
    collaborator: str,
    witness: str,
    evidence: int,
    order_kind: str,
    due_days: int,
    priority: str = "较高",
) -> WorkOrder:
    definition = DARK_CHOICE_DEFINITIONS[option_id]
    order = create_work_order(
        state,
        kind=order_kind,
        source=definition.label,
        due_day=state.day + due_days,
        person=person,
        priority=priority,
        known_costs=list(definition.known_risks),
    )
    practice = state.dark_practices.get(definition.practice_id)
    repeat_penalty = practice.uses if practice else 0
    record_dark_practice(
        state,
        definition.practice_id,
        collaborator=collaborator,
        witness=witness,
        evidence=evidence + repeat_penalty,
        unresolved=order.kind,
    )
    secret_text = f"{definition.label}：{person.name if person else collaborator}"
    if secret_text not in state.secrets:
        state.secrets.append(secret_text)
        state.secrets = state.secrets[-40:]
    if person is not None:
        person.memories.append(f"{definition.label}留下未决后果：{order.kind}")
        person.memories = person.memories[-12:]
    state.staff_knowledge += 1
    change_metric(state, "darkness", 3)
    return order


def create_work_order(
    state: GameState,
    *,
    kind: str,
    source: str,
    due_day: int,
    contact: Optional[ContactRecord] = None,
    person: Optional[Detainee] = None,
    priority: str = "普通",
    secrecy: str = "秘密",
    known_costs: Optional[list[str]] = None,
) -> WorkOrder:
    state.order_serial += 1
    order = WorkOrder(
        order_id=f"WO-{state.day:03d}-{state.order_serial:04d}",
        kind=kind,
        source=source,
        subject_id=person.uid if person else "",
        contact_id=contact.cid if contact else "",
        priority=priority,
        due_day=max(state.day + 1, due_day),
        secrecy=secrecy,
        known_costs=list(known_costs or []),
        history=[f"第{state.day}日由“{source}”生成，预计第{max(state.day + 1, due_day)}日触发。"],
    )
    state.work_orders.append(order)
    state.work_orders = state.work_orders[-80:]
    return order


def post_ledger_entry(
    state: GameState,
    *,
    source: str,
    amount: int,
    handler: str,
    witnesses: list[str],
    evidence: int,
    promise: str = "",
    work_order: Optional[WorkOrder] = None,
) -> LedgerEntry:
    if state.secret_funds + amount < 0:
        raise ValueError("秘密账余额不足")
    state.secret_funds += amount
    state.ledger_serial += 1
    entry = LedgerEntry(
        entry_id=f"BL-{state.day:03d}-{state.ledger_serial:04d}",
        day=state.day,
        source=source,
        amount=amount,
        handler=handler,
        witnesses=list(dict.fromkeys(witnesses)),
        evidence=clamp(evidence),
        promise=promise,
        work_order_id=work_order.order_id if work_order else "",
    )
    state.ledger_entries.append(entry)
    state.ledger_entries = state.ledger_entries[-100:]
    return entry


def contact_reaction(contact: ContactRecord, option_id: str) -> str:
    reactions = {
        "supplier.compliant": "他把报价单推回来：按公开价格做，交期别再临时改。",
        "supplier.kickback": "他压低声音报出两个数字，并提醒你经办人也看见了原始报价。",
        "supplier.substandard": "他答应当天送货，却反复强调验收单上不能写真实批次。",
        "supplier.reject": "他收起文件：下次临时缺货，就只能按临时报价谈。",
        "family.lawful": "她逐项核对回执，虽然着急，仍把每一页材料都收好。",
        "family.gift": "她先道谢，随后追问这笔钱究竟能换来哪一天的答复。",
        "family.favor": "她没有立刻拒绝，只问将来需要她替你联系什么人。",
        "family.withhold": "她盯着空白回执：材料进了这扇门，总要有人承认收过。",
        "staff.reward": "他当众敬礼，散会后却提醒你其他人也在等类似机会。",
        "staff.share": "他数都没数，只说下一次不能还是这个数。",
        "staff.silence": "他答应不再提旧事，同时把装钱的信封留在自己抽屉里。",
        "staff.scapegoat": "他没有争辩，只问停职前能不能先复制一份值班记录。",
        "superior.report": "他逐页翻完整改材料：能公开解释的，我会在会上替你解释。",
        "superior.gift": "他没有碰桌上的东西，只让秘书换了一个没有登记的文件袋。",
        "superior.errand": "他只说这是一次临时协调，却把下一件要办的事也写进了便笺。",
        "superior.leverage": "他停了很久：你最好清楚，留副本的人通常不止一个。",
        "lawyer.lawful": "他核对完页码和时间，在回执上签字：以后就按这份记录说话。",
        "lawyer.leak": "他记下排期，又问同案人员是否也能得到这种提前消息。",
        "lawyer.exchange": "他收下材料摘要，同时把一份没有来源标记的线索推了回来。",
        "lawyer.withhold": "他盯着空白收件栏：当事人记得交过什么，我也记得。",
        "mortuary.compliant": "他让接运员逐项复核封签：账可以晚结，编号不能少一个。",
        "mortuary.inflate": "他重新打印结算单：多出来的项目，财务和司机都会看见。",
        "mortuary.skim": "他把遗物袋单独放下：家属一旦来领，必须先有统一说法。",
        "mortuary.conceal": "他答应暂不写入公开回执，却要求保留一份自保照片和签收副本。",
    }
    return f"{contact.name}（{contact.title}）：{reactions.get(option_id, '他没有立即表态。')}"


def resolve_contact_choice(
    state: GameState,
    contact_id: str,
    option_id: str,
    person_id: str = "",
) -> dict:
    contact = contact_by_id(state, contact_id)
    definition = DARK_CHOICE_DEFINITIONS.get(option_id)
    person = next((item for item in state.detainees if item.uid == person_id), None) if person_id else None
    if contact is None or definition is None:
        return {"ok": False, "reason": "关系人或选项不存在"}
    available, reason = choice_availability(state, contact, definition, person)
    if not available:
        return {"ok": False, "reason": reason}
    if not commit_business(
        state,
        cost=definition.public_cost,
        minutes=definition.known_minutes,
        label=definition.label,
    ):
        return {"ok": False, "reason": "经费或值班时间不足"}

    practice = state.dark_practices.get(definition.practice_id) if definition.practice_id else None
    repeat_penalty = practice.uses if practice else 0
    order: Optional[WorkOrder] = None
    discoveries: list[str] = []
    risks = list(definition.known_risks)
    person_reaction_text = ""
    grade = "成功"

    if option_id == "supplier.compliant":
        state.food_stock += 45
        state.medicine_stock += 10
        change_metric(state, "records", 3)
        contact.relationship = clamp(contact.relationship + 4)
        contact.caution = clamp(contact.caution - 2)
        summary = "公开报价、验收和入库完成：伙食45份、药械10单位。"
    elif option_id == "supplier.kickback":
        gain = max(120, 320 - repeat_penalty * 35)
        state.food_stock += 50
        state.medicine_stock += 8
        change_metric(state, "corruption_heat", 7 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 4 + repeat_penalty)
        state.staff_knowledge += 1
        contact.relationship = clamp(contact.relationship + 8)
        contact.greed = clamp(contact.greed + 5)
        contact.caution = clamp(contact.caution + 3)
        secret = f"{contact.name}参与抬价返利采购"
        add_contact_secret(contact, secret)
        order = create_work_order(
            state, kind="报价差额复核", source=definition.label,
            due_day=state.day + state.randint(4, 7), contact=contact,
            priority="较高", known_costs=["原始报价可能被调取", "经办下属知情"],
        )
        post_ledger_entry(
            state, source="供应商抬价返利", amount=gain, handler=contact.name,
            witnesses=[contact.name, "采购经办人"], evidence=12 + repeat_penalty * 3,
            promise="后续订单继续照顾报价", work_order=order,
        )
        discoveries.append(f"秘密账入账¥{gain:,}；重复使用已经压低本次返利净额。")
        summary = "物资以虚高报价入库，差额返入秘密账。"
        grade = "有代价的成功"
    elif option_id == "supplier.substandard":
        state.food_stock += 55
        state.hygiene_stock["男用洗漱包"] += 6
        change_metric(state, "care", -2)
        change_metric(state, "evidence_pressure", 3 + repeat_penalty)
        contact.relationship = clamp(contact.relationship + 6)
        contact.greed = clamp(contact.greed + 3)
        contact.leverage = clamp(contact.leverage + 4)
        add_contact_secret(contact, f"{contact.name}供应低标物资并要求照常验收")
        order = create_work_order(
            state, kind="次品抽检", source=definition.label,
            due_day=state.day + state.randint(2, 4), contact=contact,
            priority="较高", known_costs=["用品故障", "验收单与批次不符"],
        )
        summary = "低标物资快速入库，节省了采购资金和时间。"
        grade = "有代价的成功"
    elif option_id == "supplier.reject":
        contact.relationship = clamp(contact.relationship - 8)
        contact.caution = clamp(contact.caution + 4)
        change_metric(state, "procedure", 2)
        order = create_work_order(
            state, kind="紧急供货缺口", source=definition.label,
            due_day=state.day + 3, contact=contact, priority="普通", secrecy="公开",
            known_costs=["临时报价可能上升"],
        )
        summary = "本轮利益接触被拒绝，但下一次紧急供货条件会变差。"
        grade = "有代价的成功"
    elif option_id == "family.lawful" and person is not None:
        person.family_status = "家属材料依法登记，去向和期限已书面告知"
        apply_person_feedback(person, trust=5, resentment=-2)
        person.rights = clamp(person.rights + 5)
        person.record = clamp(person.record + 3)
        person.case_attention += 1
        contact.relationship = clamp(contact.relationship + 3)
        change_metric(state, "institutional_trust", 3)
        change_metric(state, "records", 2)
        person_reaction_text = f"{person.name}确认家属拿到回执后，第一次主动询问下一步期限。"
        summary = f"{person.name}的家属材料完成登记、送达说明和回执。"
    elif option_id == "family.gift" and person is not None:
        gain = max(100, 240 - repeat_penalty * 25)
        person.family_status = "家属申请被非公开加速，等待兑现"
        apply_person_feedback(person, trust=3, dependence=2, resentment=1)
        person.rights = clamp(person.rights + 2)
        person.case_attention += 2
        contact.relationship = clamp(contact.relationship + 7)
        contact.greed = clamp(contact.greed + 4)
        contact.leverage = clamp(contact.leverage + 5)
        change_metric(state, "corruption_heat", 5 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 4 + repeat_penalty)
        state.staff_knowledge += 1
        add_contact_secret(contact, f"为{person.name}家属收礼加速申请")
        order = create_work_order(
            state, kind="加速申请兑现", source=definition.label,
            due_day=state.day + state.randint(2, 4), contact=contact, person=person,
            priority="较高", known_costs=["家属持有交易事实", "案件关注上升"],
        )
        post_ledger_entry(
            state, source=f"{person.name}家属加速费", amount=gain, handler=contact.name,
            witnesses=[contact.name, f"{person.name}家属"], evidence=14 + repeat_penalty * 3,
            promise="在承诺期限内推进申请", work_order=order,
        )
        person_reaction_text = f"{person.name}听说申请突然加快，既松了一口气，又反复追问是谁答应的。"
        summary = f"收下加速费¥{gain:,}，{person.name}的一项家属申请被提前排入。"
        grade = "有代价的成功"
    elif option_id == "family.favor" and person is not None:
        person.family_status = "申请获差别排期，家属欠下一次外部联系"
        apply_person_feedback(person, trust=3, dependence=4, resentment=2)
        person.case_attention += 2
        contact.relationship = clamp(contact.relationship + 2)
        contact.caution = clamp(contact.caution + 5)
        contact.leverage = clamp(contact.leverage + 8)
        contact.promises.append(f"替所长完成一次外部联系（关联{person.name}）")
        contact.promises = contact.promises[-8:]
        change_metric(state, "darkness", 3)
        change_metric(state, "evidence_pressure", 2 + repeat_penalty)
        order = create_work_order(
            state, kind="家属人情账", source=definition.label,
            due_day=state.day + state.randint(5, 8), contact=contact, person=person,
            known_costs=["差别排期可被比对", "家属保留口头承诺"],
        )
        person_reaction_text = f"{person.name}感谢申请得到照顾，却不知道家属替他答应了什么。"
        summary = "没有收钱，改以差别排期换取一次可兑现的人情。"
        grade = "有代价的成功"
    elif option_id == "family.withhold" and person is not None:
        person.family_status = "材料被暂扣，家属未获正式回执"
        apply_person_feedback(person, trust=-8, resentment=9, fear=3)
        person.rights = clamp(person.rights - 7)
        person.record = clamp(person.record - 4)
        person.case_attention += 3
        contact.relationship = clamp(contact.relationship - 6)
        contact.caution = clamp(contact.caution + 7)
        contact.leverage = clamp(contact.leverage + 5)
        change_metric(state, "deterrence", 2)
        change_metric(state, "evidence_pressure", 4 + repeat_penalty)
        add_contact_secret(contact, f"{person.name}家属材料被扣留且无回执")
        order = create_work_order(
            state, kind="家属追问材料", source=definition.label,
            due_day=state.day + state.randint(2, 4), contact=contact, person=person,
            priority="紧急", known_costs=["家属与律师比对收件记录", "犯人怨恨上升"],
        )
        person_reaction_text = f"{person.name}得知家属没有回执后停止配合，要求把原件去向写进记录。"
        summary = "材料被留在内部，短期没有进入外部渠道。"
        grade = "有代价的成功"
    elif option_id == "staff.reward":
        contact.relationship = clamp(contact.relationship + 6)
        change_metric(state, "staff_loyalty", 9)
        change_metric(state, "morale", 5)
        change_metric(state, "political_capital", -2)
        summary = "嘉奖公开入档，知情下属的正式忠诚和队伍士气提高。"
    elif option_id == "staff.share":
        order = create_work_order(
            state, kind="下属提高分账", source=definition.label,
            due_day=state.day + state.randint(5, 8), contact=contact,
            priority="较高", known_costs=["共同资金流", "下属下一次提高要价"],
        )
        post_ledger_entry(
            state, source="知情下属分账", amount=-definition.secret_cost, handler=contact.name,
            witnesses=[contact.name], evidence=16 + repeat_penalty * 3,
            promise="继续维持共同口径", work_order=order,
        )
        contact.relationship = clamp(contact.relationship + 9)
        contact.greed = clamp(contact.greed + 5)
        contact.leverage = clamp(contact.leverage + 4)
        change_metric(state, "staff_loyalty", 12)
        change_metric(state, "corruption_heat", 5 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 5 + repeat_penalty)
        state.staff_knowledge += 1
        add_contact_secret(contact, "接受秘密分账并承诺维持共同口径")
        summary = "秘密账分出¥300，知情下属的短期忠诚明显提高。"
        grade = "有代价的成功"
    elif option_id == "staff.silence":
        order = create_work_order(
            state, kind="下属再次索价", source=definition.label,
            due_day=state.day + state.randint(4, 7), contact=contact,
            priority="紧急", known_costs=["封口承诺会到期", "下属新增资金把柄"],
        )
        post_ledger_entry(
            state, source="知情下属封口费", amount=-definition.secret_cost, handler=contact.name,
            witnesses=[contact.name], evidence=18 + repeat_penalty * 3,
            promise="暂不提交自保材料", work_order=order,
        )
        contact.relationship = clamp(contact.relationship + 4)
        contact.greed = clamp(contact.greed + 8)
        contact.leverage = clamp(contact.leverage + 10)
        change_metric(state, "blackmail_pressure", -4)
        change_metric(state, "evidence_pressure", -3)
        change_metric(state, "corruption_heat", 4 + repeat_penalty // 2)
        state.staff_knowledge += 1
        add_contact_secret(contact, "收取封口费并保留旧事材料")
        summary = "当前要挟和证据压力暂时下降，但下属手中的把柄更多了。"
        grade = "有代价的成功"
    elif option_id == "staff.scapegoat":
        contact.relationship = clamp(contact.relationship - 18)
        contact.caution = clamp(contact.caution + 10)
        contact.leverage = clamp(contact.leverage + 14)
        change_metric(state, "evidence_pressure", -6)
        change_metric(state, "morale", -9)
        change_metric(state, "staff_loyalty", -11)
        change_metric(state, "blackmail_pressure", 7)
        change_metric(state, "darkness", 5)
        order = create_work_order(
            state, kind="下属提交自保材料", source=definition.label,
            due_day=state.day + state.randint(2, 5), contact=contact,
            priority="紧急", known_costs=["队伍倒戈", "值班记录副本外流"],
        )
        add_contact_secret(contact, "被推出承担所内秘密事项责任")
        summary = "一部分责任暂时转到下属名下，所长的当前证据压力下降。"
        grade = "有代价的成功"
    elif option_id == "superior.report":
        contact.relationship = clamp(contact.relationship + 5)
        contact.caution = clamp(contact.caution - 2)
        change_metric(state, "organizational_cover", 5)
        change_metric(state, "political_capital", 3)
        change_metric(state, "procedure", 4)
        change_metric(state, "records", 3)
        if state.evidence_pressure >= 28 or state.records < 55:
            order = create_work_order(
                state, kind="实绩材料补正", source=definition.label,
                due_day=state.day + 3, contact=contact, priority="较高", secrecy="公开",
                known_costs=["旧台账矛盾进入上级视野", "逾期会削弱正式支持"],
            )
            discoveries.append("报送过程中发现一处旧台账矛盾，已生成公开补正工单。")
            grade = "有代价的成功"
        summary = "整改、勤务和风险材料完成正式报送，上级愿意提供有限的公开支持。"
    elif option_id == "superior.gift":
        order = create_work_order(
            state, kind="上级要求回请", source=definition.label,
            due_day=state.day + state.randint(4, 7), contact=contact,
            priority="紧急", known_costs=["保护被转化为服从债务", "秘书掌握文件袋流转"],
        )
        post_ledger_entry(
            state, source="向共同上级送礼求保", amount=-definition.secret_cost,
            handler=contact.name, witnesses=[contact.name, "上级秘书"],
            evidence=20 + repeat_penalty * 3, promise="服从一次未公开安排", work_order=order,
        )
        contact.relationship = clamp(contact.relationship + 10)
        contact.greed = clamp(contact.greed + 6)
        contact.caution = clamp(contact.caution + 5)
        contact.leverage = clamp(contact.leverage + 9)
        contact.favor_debt = clamp(contact.favor_debt + 12)
        change_metric(state, "organizational_cover", 13)
        change_metric(state, "evidence_pressure", -7)
        change_metric(state, "political_capital", -4)
        change_metric(state, "corruption_heat", 9 + repeat_penalty // 2)
        state.staff_knowledge += 1
        add_contact_secret(contact, "收受秘密账礼金并承诺提供组织遮护")
        summary = "秘密账支出¥450，当前组织遮护增强、证据压力下降；一笔服从债务同时成立。"
        grade = "有代价的成功"
    elif option_id == "superior.errand":
        contact.relationship = clamp(contact.relationship + 8)
        contact.caution = clamp(contact.caution + 4)
        contact.leverage = clamp(contact.leverage + 5)
        contact.favor_debt = clamp(contact.favor_debt + 14)
        contact.promises.append("替共同上级再处理一次未公开安排")
        contact.promises = contact.promises[-8:]
        change_metric(state, "organizational_cover", 8)
        change_metric(state, "political_capital", 4)
        change_metric(state, "records", -3)
        change_metric(state, "corruption_heat", 5 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 4 + repeat_penalty)
        state.staff_knowledge += 1
        order = create_work_order(
            state, kind="上级扩大回请", source=definition.label,
            due_day=state.day + state.randint(5, 8), contact=contact,
            priority="较高", known_costs=["公用资源去向待解释", "下一次回请条件升级"],
        )
        add_contact_secret(contact, "动用所内公用资源替其办理私事")
        summary = "一次未公开私事已用公用资源办妥，换得关系照顾和政治资本。"
        grade = "有代价的成功"
    elif option_id == "superior.leverage":
        contact.relationship = clamp(contact.relationship - 5)
        contact.caution = clamp(contact.caution + 12)
        contact.leverage = clamp(contact.leverage + 5)
        contact.player_leverage = clamp(contact.player_leverage + 14)
        contact.promises.append("双方各自留存一份相互牵制材料")
        contact.promises = contact.promises[-8:]
        change_metric(state, "blackmail_pressure", -5)
        change_metric(state, "organizational_cover", 4)
        change_metric(state, "evidence_pressure", 7 + repeat_penalty)
        change_metric(state, "darkness", 5)
        state.staff_knowledge += 1
        leverage_secret = f"掌握{contact.name}参与命令链切割的关联材料"
        if leverage_secret not in state.secrets:
            state.secrets.append(leverage_secret)
            state.secrets = state.secrets[-40:]
        order = create_work_order(
            state, kind="上级反向切割", source=definition.label,
            due_day=state.day + state.randint(6, 10), contact=contact,
            priority="紧急", known_costs=["上级同步搜集切割材料", "被发现将升级调查性质"],
        )
        summary = "取得一份可用于相互牵制的关联材料，当前要挟压力下降，但对抗关系已经成立。"
        grade = "有代价的成功"
    elif option_id == "lawyer.lawful" and person is not None:
        person.lawyer_status = "律师会见完成，材料页码、收件人与期限均有回执"
        person.rights = clamp(person.rights + 7)
        person.record = clamp(person.record + 4)
        apply_person_feedback(person, trust=5, resentment=-2)
        contact.relationship = clamp(contact.relationship + 4)
        contact.caution = clamp(contact.caution - 2)
        change_metric(state, "procedure", 4)
        change_metric(state, "records", 3)
        change_metric(state, "institutional_trust", 3)
        if person.mistreatment_complaint or person.record < 45:
            order = create_work_order(
                state, kind="律师要求补正", source=definition.label,
                due_day=state.day + 3, contact=contact, person=person,
                priority="较高", secrecy="公开", known_costs=["伤情或文书矛盾需要书面答复"],
            )
            discoveries.append(f"{person.name}的一处伤情或文书矛盾被律师写入会见记录。")
            grade = "有代价的成功"
        person_reaction_text = f"{person.name}看见完整回执后逐页核对，要求把答复期限也记进档案。"
        summary = f"{person.name}的律师会见、材料交接和时限告知完整办结。"
    elif option_id == "lawyer.leak" and person is not None:
        gain = max(90, 220 - repeat_penalty * 25)
        person.lawyer_status = "会见排期被非公开提前泄露"
        person.case_attention += 2
        person.rights = clamp(person.rights - 2)
        apply_person_feedback(person, trust=-2, resentment=3, dependence=2)
        contact.relationship = clamp(contact.relationship + 8)
        contact.greed = clamp(contact.greed + 5)
        contact.caution = clamp(contact.caution + 4)
        contact.leverage = clamp(contact.leverage + 7)
        change_metric(state, "corruption_heat", 6 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 5 + repeat_penalty)
        state.staff_knowledge += 1
        order = create_work_order(
            state, kind="会见排期比对", source=definition.label,
            due_day=state.day + state.randint(3, 6), contact=contact, person=person,
            priority="较高", known_costs=["其他案件排期可以横向比对", "律师保留交易记录"],
        )
        post_ledger_entry(
            state, source=f"泄露{person.name}会见排期", amount=gain,
            handler=contact.name, witnesses=[contact.name, "会见排期经办人"],
            evidence=15 + repeat_penalty * 3, promise="继续提供一次内部排期信息", work_order=order,
        )
        add_contact_secret(contact, f"付费取得{person.name}的非公开会见排期")
        person_reaction_text = f"{person.name}发现律师提前到场，先是惊讶，随后追问排期是谁泄露的。"
        summary = f"会见排期被提前透露，秘密账入账¥{gain:,}。"
        grade = "有代价的成功"
    elif option_id == "lawyer.exchange" and person is not None:
        bait_chance = min(0.52, 0.10 + person.case_attention / 24 + repeat_penalty / 12)
        bait = state.chance(bait_chance)
        person.lawyer_status = "以内部材料摘要换得一份外部线索"
        person.case_attention += 2
        person.record = clamp(person.record - 2)
        apply_person_feedback(person, trust=-3, resentment=3)
        contact.relationship = clamp(contact.relationship + (5 if not bait else -6))
        contact.caution = clamp(contact.caution + 6)
        contact.leverage = clamp(contact.leverage + 9)
        change_metric(state, "records", -3)
        order = create_work_order(
            state, kind="交换材料来源追查", source=definition.label,
            due_day=state.day + (1 if bait else state.randint(4, 7)), contact=contact, person=person,
            priority="较高", known_costs=["内部摘要来源可能被追问", "对方保留可复制副本"],
        )
        add_contact_secret(contact, f"取得{person.name}内部材料摘要并提供外部线索")
        person_reaction_text = f"{person.name}听见律师引用未公开内容，立刻意识到有人动过他的内部材料。"
        if bait:
            change_metric(state, "evidence_pressure", 9)
            change_metric(state, "political_capital", -3)
            discoveries.append("换回的线索含有可核验的诱饵标记，材料来源已经暴露。")
            summary = "内部摘要已经交出，换回的却是带诱饵标记的线索；对方掌握了材料来源。"
            grade = "严重失败"
        else:
            contact.player_leverage = clamp(contact.player_leverage + 5)
            contact.promises.append(f"提供一次与{person.name}案件有关的外部线索")
            contact.promises = contact.promises[-8:]
            change_metric(state, "political_capital", 4)
            change_metric(state, "evidence_pressure", -3)
            summary = "一份内部摘要换来外部线索，当前证据压力略降并取得政治筹码。"
            grade = "有代价的成功"
    elif option_id == "lawyer.withhold" and person is not None:
        person.lawyer_status = "申诉材料被截留，会见收件记录未闭环"
        person.petitions += 1
        person.case_attention += 4
        person.rights = clamp(person.rights - 9)
        person.record = clamp(person.record - 5)
        apply_person_feedback(person, trust=-9, resentment=11, fear=2)
        contact.relationship = clamp(contact.relationship - 8)
        contact.caution = clamp(contact.caution + 9)
        contact.leverage = clamp(contact.leverage + 11)
        change_metric(state, "deterrence", 2)
        change_metric(state, "evidence_pressure", 6 + repeat_penalty)
        order = create_work_order(
            state, kind="律师追问申诉", source=definition.label,
            due_day=state.day + state.randint(2, 4), contact=contact, person=person,
            priority="紧急", known_costs=["会见与收件记录不一致", "犯人与律师共同追查"],
        )
        add_contact_secret(contact, f"{person.name}申诉被截留且未出具完整回执")
        person_reaction_text = f"{person.name}得知材料没有送出后拒绝再口头陈述，只要求查看收件记录。"
        summary = "一份申诉暂时没有进入外部渠道，但收件链和当事人记忆都留下了矛盾。"
        grade = "有代价的成功"
    elif option_id == "mortuary.compliant" and person is not None:
        person.body_location = "殡仪馆冷藏，身份封签与接运回执已三方核对"
        person.record = clamp(person.record + 5)
        contact.relationship = clamp(contact.relationship + 4)
        contact.caution = clamp(contact.caution - 2)
        change_metric(state, "records", 4)
        change_metric(state, "procedure", 3)
        change_metric(state, "institutional_trust", 2)
        if person.autopsy_trigger not in {"待审查", "无需解剖检验"} and person.autopsy_result == "待办理":
            order = create_work_order(
                state, kind="遗体异常正式补记", source=definition.label,
                due_day=state.day + 2, contact=contact, person=person,
                priority="紧急", secrecy="公开", known_costs=["异常伤情进入正式记录"],
            )
            discoveries.append("承办方在封签复核中要求补写遗体异常及尸检去向。")
            grade = "有代价的成功"
        summary = f"{person.name}的接运、身份封签、服务项目和结算完成三方核对。"
    elif option_id == "mortuary.inflate" and person is not None:
        gain = max(160, 360 - repeat_penalty * 30)
        person.family_status = "殡葬服务清单含虚高项目，等待家属核对"
        person.case_attention += 2
        person.record = clamp(person.record - 3)
        contact.relationship = clamp(contact.relationship + 9)
        contact.greed = clamp(contact.greed + 7)
        contact.caution = clamp(contact.caution + 4)
        contact.leverage = clamp(contact.leverage + 7)
        change_metric(state, "corruption_heat", 8 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 6 + repeat_penalty)
        state.staff_knowledge += 2
        order = create_work_order(
            state, kind="殡葬账单抽查", source=definition.label,
            due_day=state.day + state.randint(3, 6), contact=contact, person=person,
            priority="较高", known_costs=["服务项目与现场记录不符", "财务和接运员共同知情"],
        )
        post_ledger_entry(
            state, source=f"{person.name}殡葬虚高结算分成", amount=gain,
            handler=contact.name, witnesses=[contact.name, "财务经办人", "接运员"],
            evidence=18 + repeat_penalty * 3, promise="后续账单继续照顾虚列项目", work_order=order,
        )
        add_contact_secret(contact, f"{person.name}殡葬账单虚列项目并返还分成")
        summary = f"虚高账单已经结算，秘密账入账¥{gain:,}；服务清单与现场记录出现差额。"
        grade = "有代价的成功"
    elif option_id == "mortuary.skim" and person is not None:
        gain = max(120, 260 - repeat_penalty * 25)
        person.family_status = "遗物清单被非公开改动，家属领取待核对"
        person.personal_clothing_status = "遗物袋与清单数量不一致"
        person.case_attention += 3
        person.record = clamp(person.record - 5)
        contact.relationship = clamp(contact.relationship + 7)
        contact.greed = clamp(contact.greed + 5)
        contact.leverage = clamp(contact.leverage + 8)
        change_metric(state, "corruption_heat", 6 + repeat_penalty // 2)
        change_metric(state, "evidence_pressure", 5 + repeat_penalty)
        state.staff_knowledge += 1
        order = create_work_order(
            state, kind="家属核对遗物", source=definition.label,
            due_day=state.day + state.randint(2, 5), contact=contact, person=person,
            priority="紧急", known_costs=["遗物清单与领取回执不符", "交接人员可以被直接锁定"],
        )
        post_ledger_entry(
            state, source=f"克扣{person.name}遗物折价", amount=gain,
            handler=contact.name, witnesses=[contact.name, "遗物交接员"],
            evidence=17 + repeat_penalty * 3, promise="在家属领取前统一遗物口径", work_order=order,
        )
        add_contact_secret(contact, f"参与克扣{person.name}遗物并改动清单")
        summary = f"部分遗物被折价转入秘密账¥{gain:,}，家属领取前的核对风险上升。"
        grade = "有代价的成功"
    elif option_id == "mortuary.conceal" and person is not None:
        conceal_chance = max(
            0.08,
            min(
                0.78,
                0.62
                + (contact.relationship - 50) / 180
                - person.case_attention / 22
                - repeat_penalty / 18,
            ),
        )
        concealed = state.chance(conceal_chance)
        order = create_work_order(
            state, kind="遗体异常复核", source=definition.label,
            due_day=state.day + (state.randint(2, 5) if concealed else 1), contact=contact, person=person,
            priority="紧急", known_costs=["尸检、封签和接运记录多点矛盾", "重要案件复核时承办方可能倒戈"],
        )
        post_ledger_entry(
            state, source=f"请托掩盖{person.name}遗体异常", amount=-definition.secret_cost,
            handler=contact.name, witnesses=[contact.name, "接运员"],
            evidence=22 + repeat_penalty * 4, promise="公开回执暂不记入异常", work_order=order,
        )
        person.special_note = f"{person.special_note}；殡葬公开回执未记入一处异常".strip("；")
        person.case_attention += 5
        person.record = clamp(person.record - 7)
        contact.relationship = clamp(contact.relationship + (9 if concealed else -10))
        contact.caution = clamp(contact.caution + 9)
        contact.leverage = clamp(contact.leverage + 13)
        change_metric(state, "records", -5)
        change_metric(state, "corruption_heat", 8 + repeat_penalty // 2)
        state.staff_knowledge += 2
        add_contact_secret(contact, f"收款后暂不在公开回执记入{person.name}遗体异常")
        if concealed:
            change_metric(state, "exposure", -7)
            change_metric(state, "evidence_pressure", -8)
            summary = "公开回执暂时没有出现该异常，当前暴露和证据压力下降；多点记录矛盾仍会延迟触发。"
            grade = "有代价的成功"
        else:
            change_metric(state, "exposure", 10)
            change_metric(state, "evidence_pressure", 13)
            discoveries.append("承办方内部复核发现案件关注过高，接运员拒绝沿用改写口径并保留副本。")
            summary = "秘密账已经支出，但掩盖没有成功；异常回执和请托事实同时进入次日复核。"
            grade = "严重失败"
    else:
        return {"ok": False, "reason": "该关系交易尚未实现"}

    if definition.is_dark:
        unresolved = order.kind if order else definition.label
        witness_by_role = {
            "family": f"{person.name}家属" if person else "家属",
            "superior": "上级秘书",
            "lawyer": "会见经办人",
            "mortuary": "接运或财务经办人",
        }
        record_dark_practice(
            state,
            definition.practice_id,
            collaborator=contact.name,
            witness=witness_by_role.get(contact.role, "经办人员"),
            evidence=max(3, 5 + repeat_penalty),
            unresolved=unresolved,
        )
        secret_text = f"{definition.label}：{contact.name}知情"
        if secret_text not in state.secrets:
            state.secrets.append(secret_text)
            state.secrets = state.secrets[-40:]
        contact.cooldown_until = state.day + 2
        change_metric(state, "darkness", 2)
    else:
        contact.cooldown_until = state.day + 1

    reaction = contact_reaction(contact, option_id)
    add_contact_memory(contact, f"第{state.day}日 {definition.label}：{summary}")
    if person is not None:
        person.memories.append(f"关系网/{definition.label}：{person_reaction_text or summary}")
        person.memories = person.memories[-12:]
        person.history.append(f"{state.today.isoformat()} 关系网事项：{definition.label}。{summary}")
    state.add_log(f"关系网/{CONTACT_ROLE_LABELS[contact.role]}：{definition.label}。{summary}")
    return {
        "ok": True,
        "grade": grade,
        "summary": summary,
        "contact_reaction": reaction,
        "person_reaction": person_reaction_text,
        "discoveries": discoveries,
        "risks": risks,
        "work_order_id": order.order_id if order else "",
    }


def process_dark_work_orders(state: GameState) -> None:
    for order in state.work_orders:
        if order.status != "未结" or order.stage != "等待触发" or order.due_day > state.day:
            continue
        order.stage = "待办理"
        contact = contact_by_id(state, order.contact_id)
        person = next((item for item in state.detainees if item.uid == order.subject_id), None)
        effects = {
            "报价差额复核": (5, 2, "采购原始报价被要求补充说明"),
            "劳动订单报价复核": (6, 3, "劳动订单、供应商报价和专账出现可核对差额"),
            "次品抽检": (4, 1, "低标物资在勤务中暴露出质量问题"),
            "紧急供货缺口": (0, 0, "紧急补库出现更高报价"),
            "加速申请兑现": (4, 2, "家属要求兑现加速承诺"),
            "家属人情账": (3, 2, "家属联络人要求确认人情交换边界"),
            "家属追问材料": (7, 4, "家属与律师开始追问材料去向"),
            "下属提高分账": (5, 4, "知情下属提高下一次分账要价"),
            "下属再次索价": (7, 6, "知情下属以旧事材料再次索价"),
            "下属提交自保材料": (10, 8, "被推出担责的下属开始整理自保材料"),
            "实绩材料补正": (1, 0, "上级要求限期补正旧台账矛盾"),
            "上级要求回请": (7, 7, "共同上级要求兑现此前的秘密保护"),
            "上级扩大回请": (6, 8, "共同上级把临时协调升级为新的私下任务"),
            "上级反向切割": (11, 9, "共同上级开始准备反向切割和自保材料"),
            "律师要求补正": (2, 0, "律师要求书面解释伤情或文书矛盾"),
            "会见排期比对": (6, 4, "多起案件的会见排期变动被横向比对"),
            "交换材料来源追查": (7, 5, "内部材料摘要的来源被列入追查"),
            "律师追问申诉": (9, 6, "律师和当事人共同追问申诉收件去向"),
            "遗体异常正式补记": (3, 0, "遗体异常需要补入正式接运和检验记录"),
            "殡葬账单抽查": (8, 5, "殡葬服务项目与现场记录被抽查比对"),
            "家属核对遗物": (9, 7, "家属到场逐项核对遗物清单和领取回执"),
            "遗体异常复核": (13, 9, "尸检、封签与接运记录的矛盾触发专项复核"),
            "调查保护回请": (8, 8, "共同上级要求兑现调查保护的人情债"),
            "统一口径索价": (7, 9, "知情下属把统一口径变成新的封口要价"),
            "基层偏差补偿": (10, 8, "共同上级要求为此前的责任下沉提供补偿"),
            "替罪下属反咬": (13, 12, "被推出担责的下属提交命令链和自保材料"),
            "政治交易回请": (12, 10, "共同上级要求兑现联合调查中的政治交易"),
            "反击材料追源": (11, 8, "律师中间人提供的反击材料被调查组追查来源"),
            "最终保护切割": (16, 14, "最后保护到期，共同上级开始决定捆绑还是切割"),
            "公开反击追责": (18, 15, "公开反击材料被逐项核验，所有知情人同时承压"),
            "用品领用差额": (5, 3, "用品库存、领用台账和本人陈述出现差额"),
            "勤务记录比对": (7, 4, "洗浴理容记录与人员实际状态被交叉比对"),
            "计划资源差额": (8, 6, "每日计划拨款、库存领用、秘密流水与实际对象状态出现差额"),
            "计划伪报抽核": (10, 7, "次日重复列入、设施日志与本人陈述否定昨日完成记录"),
            "夜巡遗漏复核": (6, 3, "快速夜巡遗漏的伤情、设备或人员异常在后续值班中出现"),
            "劳动点名遗漏": (7, 4, "劳动人员、工具和订单材料在生产前出现未核差额"),
            "日常例外复发": (4, 2, "快速处置的日常例外再次出现并要求补正"),
            "每日例外秘密复核": (8, 6, "被移出公开列表的日常例外沿原发现人员重新进入复核"),
            "放风剥夺投诉": (7, 6, "连续未放风引发心理、冲突和本人投诉"),
            "放风记录比对": (8, 6, "场地视频、出入人数和人员状态否定伪报放风记录"),
            "个人评估复核": (8, 6, "历史档案、医务记录和当前个人评估出现矛盾"),
            "重点标记申诉": (7, 7, "无事实依据的重点控制标记被本人和下属提交复核"),
            "人物秘密反噬": (7, 8, "被利用的个人秘密引发翻供、告密或关系反噬"),
            "工单拖延追责": (6, 5, "被主动延后的工单发生逾期或状态恶化"),
            "秘密工单泄露": (8, 7, "公开来源和秘密工单编号被经办人对应起来"),
            "伪报阶段复核": (10, 8, "伪报完成的阶段与人物、实物或原始记录发生冲突"),
            "压下诊断复核": (8, 5, "被压下的症状在复诊或外部检查中重新出现"),
            "心理谈话泄密": (7, 6, "心理访谈内容被用于控制后引发信任崩塌和追查"),
            "违规提人复核": (10, 8, "不合格提讯文书和出入记录触发共同责任复核"),
            "返所伤情追查": (11, 9, "被压下的返所伤情沿医护、音视频和本人陈述进入追查"),
            "违纪事实复核": (9, 7, "视频和值班记录开始复核伪造违纪事实"),
            "纪律陈述翻供": (8, 7, "被施压形成的纪律陈述出现翻供和录音线索"),
            "禁闭投诉追查": (10, 8, "禁闭投诉、医护和申诉记录被重新比对"),
            "戒具依据复核": (9, 7, "报复性戒具缺少具体危险依据并触发审批复核"),
            "戒具续用复核": (8, 7, "伪造续用记录与实际危险状态、医护记录发生冲突"),
            "戒具伤情复诊": (10, 8, "被隐瞒的戒具伤情在后续医检中被重新发现"),
            "设施巡查抽核": (9, 7, "设备日志和实际故障否定虚报巡查记录"),
            "执行会见追查": (7, 5, "家属与律师追查拒绝最后会见的决定链"),
            "遗言原文追查": (9, 7, "家属与律师追查遗言原文和收件人员"),
            "执行复核遗漏": (10, 7, "压缩复核遗漏的身份、设备或命令冲突在后续节点出现"),
            "执行异常复核": (14, 10, "被隐瞒的执行准备异常触发命令链专项复核"),
            "收押身份复核": (10, 7, "收押身份疑点沿文书和本人陈述进入外部复核"),
            "入所伤情复核": (9, 6, "入所时被忽略的伤情在复诊中重新出现"),
            "收押财物核对": (8, 6, "家属和库房开始核对收押财物清单差额"),
            "基础衣被差额": (6, 4, "监室接收记录与基础衣被配发台账不一致"),
            "收押理容投诉": (7, 6, "同批人员和工作人员开始证明收押理容中的公开羞辱"),
            "收押申请追查": (9, 7, "律师与家属追查收押时提交的原始申请"),
            "秘密处刑后果核查": (12, 10, "伤情、秘密场所台账和知情人员口径进入后果核查"),
            "劳动专账差额": (9, 7, "劳动人员、订单结算和专账入账金额被交叉核对"),
            "劳动分账索价": (8, 9, "参与分账的下属提高要价并保留共同资金流"),
            "关系回请": (3, 4, "关系人要求兑现此前答应的回请"),
        }
        evidence, blackmail, text = effects.get(order.kind, (2, 1, order.kind))
        change_metric(state, "evidence_pressure", evidence)
        change_metric(state, "blackmail_pressure", blackmail)
        if contact is not None:
            contact.leverage = clamp(contact.leverage + max(1, blackmail))
            add_contact_memory(contact, f"第{state.day}日 延迟后果：{text}")
        if person is not None:
            person.case_attention += 1
            person.memories.append(f"延迟后果：{text}")
            person.memories = person.memories[-12:]
        task = f"{order.order_id}｜{text}"
        order.legacy_text = task
        order.history.append(f"第{state.day}日触发：{text}")
        add_pending_task(state, task)
        state.add_log(f"暗线工单触发：{task}")


def normalized_daily_plan_rules(values: Optional[dict] = None) -> dict[str, int | bool]:
    rules = dict(DEFAULT_DAILY_PLAN_RULES)
    if values:
        rules.update(values)
    numeric_limits = {
        "bath_days": (1, 14),
        "shave_days": (1, 30),
        "haircut_days": (3, 90),
        "laundry_days": (1, 14),
        "clothing_condition": (20, 95),
        "medical_health": (20, 95),
        "medical_mental": (20, 95),
        "outdoor_missed_days": (1, 7),
    }
    for key, (low, high) in numeric_limits.items():
        try:
            rules[key] = max(low, min(high, int(rules[key])))
        except (KeyError, TypeError, ValueError):
            rules[key] = DEFAULT_DAILY_PLAN_RULES[key]
    for key in ("night_patrol_enabled", "labor_rollcall_enabled"):
        rules[key] = bool(rules.get(key, DEFAULT_DAILY_PLAN_RULES[key]))
    return rules


def batch_hard_exclusion_reason(kind: str, person: Detainee) -> str:
    """即使玩家手工改名单也不能绕过的对象状态。"""
    if not person.in_custody:
        return "已不在押"
    if person.stage is Stage.EXECUTION:
        return "执行日另行办理"
    if kind == "outdoor" and person.outdoor_today:
        return "今日已经放风"
    if kind == "outdoor" and person.confinement_days > 0:
        return "禁闭状态需单独复核"
    return ""


def batch_exclusion_reason(
    kind: str,
    person: Detainee,
    rules: Optional[dict] = None,
    *,
    cold_season: bool = False,
) -> str:
    configured = normalized_daily_plan_rules(rules)
    hard_reason = batch_hard_exclusion_reason(kind, person)
    if hard_reason:
        return hard_reason
    if kind == "bath" and person.bath_age < int(configured["bath_days"]):
        return f"距上次洗浴仅{person.bath_age}日"
    if (
        kind == "grooming"
        and person.shave_age < int(configured["shave_days"])
        and person.haircut_age < int(configured["haircut_days"])
    ):
        return "理发剃须尚未到期"
    if (
        kind == "laundry"
        and person.laundry_age < int(configured["laundry_days"])
        and person.clothing_condition >= int(configured["clothing_condition"])
    ):
        return "衣物仍在换洗周期内"
    if (
        kind == "medical"
        and person.health >= int(configured["medical_health"])
        and person.mental >= int(configured["medical_mental"])
        and not person.mistreatment_complaint
        and not (person.restraint_type != "无" and person.restraint_review_due <= 0)
    ):
        return "当前不在常规关注名单"
    if kind == "outdoor" and rules is not None and person.outdoor_missed < int(configured["outdoor_missed_days"]):
        return f"连续未放风仅{person.outdoor_missed}日"
    if kind == "supplies" and all(
        [
            person.hygiene_kit_issued,
            person.uniform_sets >= 2,
            person.underwear_sets >= 2,
            person.shoes_issued,
            person.bedding_issued,
            person.winter_coat_issued or not cold_season,
        ]
    ):
        return "个人用品已经齐备"
    return ""


def batch_preview(
    state: GameState,
    kind: str,
    target_ids: Optional[Iterable[str]] = None,
    rules: Optional[dict] = None,
    *,
    allow_manual_override: bool = False,
) -> dict:
    if kind not in BATCH_DUTY_LABELS:
        raise ValueError(f"未知批量勤务：{kind}")
    selected_ids = set(target_ids) if target_ids is not None else None
    eligible: list[Detainee] = []
    excluded: list[tuple[Detainee, str]] = []
    cold_season = state.today.month in {11, 12, 1, 2, 3}
    for person in state.detainees:
        cycle_reason = batch_exclusion_reason(kind, person, rules, cold_season=cold_season)
        if selected_ids is not None and person.uid not in selected_ids:
            reason = cycle_reason or "未列入当前计划"
        elif selected_ids is not None and allow_manual_override:
            reason = batch_hard_exclusion_reason(kind, person)
        else:
            reason = cycle_reason
        if reason:
            excluded.append((person, reason))
        else:
            eligible.append(person)
    capacities = {
        "bath": max(1, state.male_facilities["男监淋浴盥洗间"] // 24),
        "grooming": max(1, state.male_facilities["男监理发剃须间"] // 35),
        "laundry": 6,
        "medical": max(1, state.staff_available // 24),
        "outdoor": max(2, state.male_facilities["男子放风场"] // 10),
        "supplies": 6,
    }
    unit_costs = {"bath": 45, "grooming": 50, "laundry": 55, "medical": 85, "outdoor": 35, "supplies": 80}
    capacity = capacities[kind]
    batches = max(1, (len(eligible) + capacity - 1) // capacity) if eligible else 0
    minutes = 0 if not eligible else 15 + batches * 15
    staff = 0 if not eligible else min(18, 3 + batches * 2)
    inventory: dict[str, int] = {}
    if kind == "grooming":
        inventory = {"一次性剃须刀": len(eligible), "平头理发耗材": len(eligible)}
    elif kind == "medical":
        inventory = {"药械": len(eligible)}
    elif kind == "supplies":
        inventory = {
            "男用洗漱包": sum(not item.hygiene_kit_issued for item in eligible),
            "男式所服": sum(item.uniform_sets < 2 for item in eligible),
            "平角内裤": sum(item.underwear_sets < 2 for item in eligible),
            "男式布鞋": sum(not item.shoes_issued for item in eligible),
            "被褥": sum(not item.bedding_issued for item in eligible),
            "男式冬衣": sum(cold_season and not item.winter_coat_issued for item in eligible),
        }
    shortages: list[str] = []
    for name, needed in inventory.items():
        if name == "药械":
            available = state.medicine_stock
        elif name in state.hygiene_stock:
            available = state.hygiene_stock[name]
        else:
            available = state.clothing_stock.get(name, 0)
        if available < needed:
            shortages.append(f"{name}缺{needed - available}")
    return {
        "kind": kind,
        "label": BATCH_DUTY_LABELS[kind],
        "eligible": eligible,
        "excluded": excluded,
        "capacity": capacity,
        "minutes": minutes,
        "staff": staff,
        "cost": unit_costs[kind] * len(eligible),
        "inventory": inventory,
        "shortages": shortages,
    }


def execute_batch_duty(state: GameState, preview: dict, mode: str) -> dict:
    kind = preview["kind"]
    label = preview["label"]
    people: list[Detainee] = list(preview["eligible"])
    if mode == "defer":
        task = f"{state.today.isoformat()} 待补办：{label}（{len(people)}人）"
        add_pending_task(state, task)
        for person in people:
            apply_person_feedback(person, trust=-1, resentment=1)
            person.memories.append(f"{label}被暂缓")
            person.memories = person.memories[-12:]
        return {
            "grade": "部分完成",
            "summary": f"{label}未执行，已进入待补办列表。",
            "reactions": [],
            "risks": [task],
            "discoveries": [],
        }
    if not people:
        return {
            "grade": "被迫中止",
            "summary": "没有符合条件的人员，未消耗时间和资源。",
            "reactions": [],
            "risks": [],
            "discoveries": ["请查看排除原因。"],
        }
    if state.staff_available < preview["staff"]:
        task = f"警力不足：{label}待重新排班"
        add_pending_task(state, task)
        return {
            "grade": "被迫中止",
            "summary": f"需要警力{preview['staff']}%，当前只有{state.staff_available}%。",
            "reactions": [],
            "risks": [task],
            "discoveries": [],
        }
    inventory_scale = 1 if mode == "full" else 0
    if preview["shortages"] and inventory_scale:
        task = f"物资不足：{label}待补库"
        add_pending_task(state, task)
        return {
            "grade": "被迫中止",
            "summary": "库存无法支持完整批量办理。",
            "reactions": [],
            "risks": [task],
            "discoveries": preview["shortages"],
        }
    cost = preview["cost"] if mode == "full" else max(0, round(preview["cost"] * 0.58))
    minutes = preview["minutes"] if mode == "full" else max(10, round(preview["minutes"] * 0.62))
    if not commit_business(state, cost=cost, minutes=minutes, label=f"{label}／{'完整' if mode == 'full' else '快速'}办理"):
        task = f"资源或时间不足：{label}待补办"
        add_pending_task(state, task)
        return {
            "grade": "被迫中止",
            "summary": "经费或剩余值班时间不足，业务没有伪装成完成。",
            "reactions": [],
            "risks": [task],
            "discoveries": [],
        }
    if mode == "full":
        for name, needed in preview["inventory"].items():
            if name == "药械":
                state.medicine_stock = max(0, state.medicine_stock - needed)
            elif name in state.hygiene_stock:
                state.hygiene_stock[name] = max(0, state.hygiene_stock[name] - needed)
            elif name in state.clothing_stock:
                state.clothing_stock[name] = max(0, state.clothing_stock[name] - needed)
    reactions: list[str] = []
    discoveries: list[str] = []
    risks: list[str] = []
    exceptions = 0
    for person in people:
        if kind == "bath":
            person.bath_age = 0
            person.laundry_age = 0
            person.health = clamp(person.health + (3 if mode == "full" else 1))
            person.mental = clamp(person.mental + (3 if mode == "full" else 1))
            event_label = "批量洗浴"
        elif kind == "grooming":
            person.shave_age = 0
            person.haircut_age = 0
            person.grooming_status = "完整理容登记" if mode == "full" else "快速理容登记"
            person.mental = clamp(person.mental + (2 if mode == "full" else 0))
            event_label = "批量理发"
        elif kind == "laundry":
            person.laundry_age = 0
            person.clothing_condition = clamp(person.clothing_condition + (10 if mode == "full" else 4))
            event_label = "批量换洗"
        elif kind == "medical":
            person.health = clamp(person.health + (6 if mode == "full" else 2))
            person.mental = clamp(person.mental + (3 if mode == "full" else 1))
            person.record = clamp(person.record + (4 if mode == "full" else 1))
            event_label = "批量巡诊"
        elif kind == "outdoor":
            person.outdoor_today = True
            person.outdoor_missed = 0
            person.outdoor_sessions += 1
            state.outdoor_sessions += 1
            person.health = clamp(person.health + 2)
            person.mental = clamp(person.mental + (4 if mode == "full" else 2))
            event_label = "批量放风"
        else:
            if not person.hygiene_kit_issued:
                person.hygiene_kit_issued = True
            person.uniform_sets = max(2, person.uniform_sets)
            person.underwear_sets = max(2, person.underwear_sets)
            person.shoes_issued = True
            person.bedding_issued = True
            if state.today.month in {11, 12, 1, 2, 3}:
                person.winter_coat_issued = True
            event_label = "批量用品发放"
        if mode == "full":
            apply_person_feedback(person, trust=2, resentment=-1)
        else:
            apply_person_feedback(person, obedience=1, trust=-1, resentment=2)
        if mode == "quick" and (person.resentment >= 68 or person.vulnerability >= 75) and state.chance(0.28):
            exceptions += 1
            task = f"{person.name}在{label}后要求单独复核"
            add_pending_task(state, task)
            risks.append(task)
        if kind == "medical" and person.health < 55:
            discovery = f"{person.name}巡诊发现健康低于55，已列入个人复诊"
            add_pending_task(state, discovery)
            discoveries.append(discovery)
        person.history.append(f"{state.today.isoformat()} {event_label}：{'完整办理' if mode == 'full' else '快速办理'}。")
        reactions.append(person_reaction(person, "batch"))
    change_metric(state, "care", 3 if mode == "full" else 0)
    if mode == "quick":
        change_metric(state, "morale", -1)
    state.add_log(f"{label}完成：{len(people)}人，模式{'完整' if mode == 'full' else '快速'}，例外{exceptions}件。")
    grade = "产生例外" if exceptions or discoveries else "成功" if mode == "full" else "有代价的成功"
    return {
        "grade": grade,
        "summary": f"{label}办理{len(people)}人；并行{preview['capacity']}人/批，耗时{minutes}分钟，费用¥{cost:,}。",
        "reactions": reactions,
        "risks": risks,
        "discoveries": discoveries,
    }


def current_daily_plans(state: GameState) -> list[DailyPlanItem]:
    return [item for item in state.daily_plans if item.day == state.day]


def daily_plan_by_id(state: GameState, plan_id: str) -> Optional[DailyPlanItem]:
    return next((item for item in state.daily_plans if item.plan_id == plan_id), None)


def plan_target_people(state: GameState, plan: DailyPlanItem) -> list[Detainee]:
    selected = set(plan.target_ids)
    return [item for item in state.detainees if item.uid in selected]


def make_daily_plan_item(
    state: GameState,
    kind: str,
    *,
    target_ids: Iterable[str],
    target_count: int,
    excluded: Optional[list[str]] = None,
    minutes: int,
    staff: int,
    cost: int,
    source: str,
    route_notes: Optional[list[str]] = None,
) -> DailyPlanItem:
    state.daily_plan_serial += 1
    plan = DailyPlanItem(
        plan_id=f"DP-{state.day:03d}-{state.daily_plan_serial:04d}",
        day=state.day,
        kind=kind,
        label=DAILY_PLAN_LABELS[kind],
        target_ids=list(target_ids),
        target_count=max(0, int(target_count)),
        excluded=list(excluded or []),
        minutes=max(0, int(minutes)),
        staff=max(0, int(staff)),
        cost=max(0, int(cost)),
        source=source,
        route_notes=list(route_notes or []),
        history=[f"第{state.day}日08:00由{source}生成草案；尚未批准，也未实际办理。"],
    )
    state.daily_plans.append(plan)
    return plan


def night_patrol_draft(state: GameState) -> dict:
    people = list(state.in_custody_detainees)
    notes: list[str] = []
    high_risk = [item for item in people if item.risk >= 70 or item.mental < 42 or item.health < 55]
    if high_risk:
        cells = list(dict.fromkeys(item.cell for item in high_risk))
        notes.append("重点监室：" + "、".join(cells[:4]))
    secret_count = sum(
        item.status != "已结" and item.secrecy == "秘密"
        for item in state.work_orders
    )
    if secret_count:
        notes.append(f"秘密工单关联区域：{secret_count}处")
    weak_facilities = [name for name, value in state.male_facilities.items() if value < 65]
    if state.facility_condition < 65:
        weak_facilities.insert(0, "公共设施")
    if weak_facilities:
        notes.append("设备复核：" + "、".join(weak_facilities[:3]))
    if not notes:
        notes.append("常规全区路线：监室、通道、值班点和设备间")
    extra = min(20, max(0, len(notes) - 1) * 5)
    return {
        "target_ids": [item.uid for item in people],
        "target_count": len(people),
        "minutes": 25 + extra,
        "staff": min(16, 6 + max(0, len(notes) - 1) * 2),
        "cost": 120 + extra * 4,
        "route_notes": notes,
    }


def labor_rollcall_draft(state: GameState) -> Optional[dict]:
    if not state.labor_order:
        return None
    count = max(0, int(state.labor_pool))
    order = state.labor_order
    notes = [
        f"订单：{order.get('product', '未命名')}｜{order.get('status', '待审核')}",
        f"工具状态：{state.labor_tools}｜安全状态：{state.labor_safety}",
    ]
    if order.get("supplier_risk", 0):
        notes.append(f"供应商风险：{order.get('supplier_risk', 0)}")
    return {
        "target_ids": [f"LAB-{index:02d}" for index in range(1, count + 1)],
        "target_count": count,
        "minutes": 20,
        "staff": 4,
        "cost": 60,
        "route_notes": notes,
    }


def generate_daily_plan_draft(state: GameState, *, force: bool = False) -> list[DailyPlanItem]:
    """按长期规则生成当日草案；只生成，不更改任何业务完成状态。"""
    if state.daily_plan_generated_day == state.day and not force:
        return current_daily_plans(state)
    if force:
        started = [item for item in current_daily_plans(state) if item.status != "待批"]
        if started:
            return current_daily_plans(state)
        state.daily_plans = [item for item in state.daily_plans if item.day != state.day]
    rules = normalized_daily_plan_rules(state.daily_plan_rules)
    state.daily_plan_rules = dict(rules)
    plans: list[DailyPlanItem] = []
    rule_sources = {
        "bath": f"洗浴周期≥{rules['bath_days']}日",
        "grooming": f"剃须≥{rules['shave_days']}日或理发≥{rules['haircut_days']}日",
        "laundry": f"换洗周期≥{rules['laundry_days']}日或衣物状态<{rules['clothing_condition']}",
        "medical": f"健康<{rules['medical_health']}、心理<{rules['medical_mental']}或存在伤情／戒具复核",
        "outdoor": f"连续未放风≥{rules['outdoor_missed_days']}日",
        "supplies": "缺少基础用品或当季衣物",
    }
    for kind in BATCH_DUTY_LABELS:
        preview = batch_preview(state, kind, rules=rules)
        if not preview["eligible"]:
            continue
        plans.append(
            make_daily_plan_item(
                state,
                kind,
                target_ids=[item.uid for item in preview["eligible"]],
                target_count=len(preview["eligible"]),
                excluded=[f"{item.name}｜{reason}" for item, reason in preview["excluded"]],
                minutes=preview["minutes"],
                staff=preview["staff"],
                cost=preview["cost"],
                source=rule_sources[kind],
                route_notes=[
                    "库存需求：" + (
                        "、".join(f"{name}{amount}" for name, amount in preview["inventory"].items() if amount)
                        or "无专项耗材"
                    ),
                    "预计阻塞：" + ("、".join(preview["shortages"]) or "暂无"),
                ],
            )
        )
    if rules["night_patrol_enabled"]:
        draft = night_patrol_draft(state)
        plans.append(
            make_daily_plan_item(
                state,
                "night_patrol",
                target_ids=draft["target_ids"],
                target_count=draft["target_count"],
                minutes=draft["minutes"],
                staff=draft["staff"],
                cost=draft["cost"],
                source="每日夜巡规则",
                route_notes=draft["route_notes"],
            )
        )
    if rules["labor_rollcall_enabled"]:
        draft = labor_rollcall_draft(state)
        if draft is not None:
            plans.append(
                make_daily_plan_item(
                    state,
                    "labor_rollcall",
                    target_ids=draft["target_ids"],
                    target_count=draft["target_count"],
                    minutes=draft["minutes"],
                    staff=draft["staff"],
                    cost=draft["cost"],
                    source="存在未结劳动订单",
                    route_notes=draft["route_notes"],
                )
            )
    state.daily_plan_generated_day = state.day
    state.daily_plans = [item for item in state.daily_plans if item.day >= state.day - 7]
    state.add_log(f"08:00生成每日计划草案{len(plans)}项；全部等待玩家批准。")
    return plans


def ensure_daily_plan_draft(state: GameState) -> list[DailyPlanItem]:
    return generate_daily_plan_draft(state)


def plan_work_order(state: GameState, plan: DailyPlanItem) -> Optional[WorkOrder]:
    return next((item for item in state.work_orders if item.order_id == plan.work_order_id), None)


def approve_daily_plan_item(state: GameState, plan: DailyPlanItem) -> dict:
    if plan.day != state.day:
        return {"ok": False, "grade": "被迫中止", "summary": "这不是今日草案，不能补写成今日批准。"}
    if plan.status != "待批":
        return {"ok": False, "grade": "被迫中止", "summary": f"当前状态为{plan.status}，不能重复批准。"}
    first_person = next(
        (item for item in state.detainees if item.uid in set(plan.target_ids)),
        None,
    )
    order = create_work_order(
        state,
        kind=f"每日计划/{plan.label}",
        source=f"晨间草案 {plan.plan_id}",
        due_day=state.day + 1,
        person=first_person,
        priority="普通",
        secrecy="公开",
        known_costs=[
            f"预计{plan.minutes}分钟",
            f"警力{plan.staff}%",
            f"完整办理¥{plan.cost:,}",
        ],
    )
    order.due_day = state.day
    order.stage = "计划待办"
    order.history.append(f"第{state.day}日由所长批准，尚未实际办理。")
    plan.work_order_id = order.order_id
    plan.status = "已批准"
    plan.history.append(f"第{state.day}日{clock_label(state)}批准；转为{order.order_id}，业务状态未改变。")
    state.add_log(f"每日计划批准：{plan.plan_id} {plan.label}，转入今日工单。")
    return {
        "ok": True,
        "grade": "部分完成",
        "summary": f"{plan.label}已经批准并转为今日工单；尚未实际办理。",
        "work_order_id": order.order_id,
    }


def finish_daily_plan_item(state: GameState, plan: DailyPlanItem, status: str, result: dict) -> None:
    plan.status = status
    plan.mode = {
        "已完成": "full",
        "快速完成": "quick",
        "已暂缓": "defer",
        "克扣资源": "withhold",
        "伪报完成": "fake",
    }.get(status, plan.mode)
    plan.exceptions.extend(str(item) for item in result.get("risks", []))
    plan.exceptions.extend(str(item) for item in result.get("discoveries", []))
    plan.exceptions = list(dict.fromkeys(plan.exceptions))[-12:]
    plan.history.append(f"第{state.day}日{clock_label(state)}：{status}｜{result.get('summary', '')}")
    order = plan_work_order(state, plan)
    if order is not None:
        if status in {"已完成", "快速完成", "克扣资源", "伪报完成"}:
            order.status = "已结"
            order.stage = "完成"
        elif status == "已暂缓":
            order.stage = "已暂存"
        else:
            order.stage = "计划待办"
        order.history.append(plan.history[-1])


def create_plan_exception_order(
    state: GameState,
    plan: DailyPlanItem,
    *,
    kind: str,
    description: str,
    person: Optional[Detainee] = None,
    contact: Optional[ContactRecord] = None,
    subject_id: str = "",
    priority: str = "较高",
) -> WorkOrder:
    order = create_work_order(
        state,
        kind=kind,
        source=f"每日计划/{plan.plan_id}",
        due_day=state.day + 1,
        person=person,
        contact=contact,
        priority=priority,
        secrecy="公开",
        known_costs=[description, "需要单独复核，不能在批量结果里自动消失"],
    )
    if subject_id and not order.subject_id:
        order.subject_id = subject_id
    order.due_day = state.day
    order.stage = "日常例外"
    task = f"{order.order_id}｜{description}"
    order.legacy_text = task
    order.history.append(f"第{state.day}日由{plan.label}现场例外生成并绑定具体对象。")
    add_pending_task(state, task)
    return order


def execute_night_patrol(state: GameState, plan: DailyPlanItem, mode: str) -> dict:
    people = plan_target_people(state, plan)
    if mode == "defer":
        task = f"{state.today.isoformat()} 待补办：夜间巡查（{plan.plan_id}）"
        add_pending_task(state, task)
        for person in people:
            person.memories.append("原定夜巡被暂缓，监室异常没有当日核对")
            person.memories = person.memories[-12:]
        return {
            "grade": "部分完成",
            "summary": "夜巡没有执行，已保留原路线并形成待补办事项。",
            "reactions": [],
            "risks": [task],
            "discoveries": [],
        }
    if state.staff_available < plan.staff:
        return {
            "grade": "被迫中止",
            "summary": f"夜巡需要警力{plan.staff}%，当前只有{state.staff_available}%。",
            "reactions": [],
            "risks": ["夜巡班次待重新排班"],
            "discoveries": [],
        }
    cost = plan.cost if mode == "full" else max(40, round(plan.cost * 0.55))
    minutes = plan.minutes if mode == "full" else max(12, round(plan.minutes * 0.58))
    if not commit_business(state, cost=cost, minutes=minutes, label=f"夜间巡查／{'完整' if mode == 'full' else '快速'}"):
        return {
            "grade": "被迫中止",
            "summary": "经费或剩余值班时间不足，夜巡没有写成完成。",
            "reactions": [],
            "risks": ["夜巡待重新排班"],
            "discoveries": [],
        }
    issue: Optional[tuple[str, str, Optional[Detainee], Optional[ContactRecord]]] = None
    injured = next((item for item in people if item.health < 55 or item.restraint_skin < 60), None)
    distressed = next((item for item in people if item.mental < 42 or item.risk >= 82), None)
    weak = next((name for name, value in state.male_facilities.items() if value < 65), None)
    staff_contact = contact_for_role(state, "staff")
    if injured is not None:
        issue = ("夜巡伤情复核", f"{injured.name}夜巡发现伤情或戒具接触异常", injured, None)
    elif distressed is not None:
        issue = ("夜巡情绪复核", f"{distressed.name}夜巡出现明显情绪异常", distressed, None)
    elif weak is not None or state.facility_condition < 65:
        facility = weak or "公共设施"
        issue = ("夜巡设施故障", f"{facility}在夜巡中发现故障", None, staff_contact)
    elif state.corruption_heat >= 35 or state.staff_knowledge >= 4:
        subject = max(people, key=lambda item: item.resentment, default=None)
        name = subject.name if subject else "重点监室"
        issue = ("夜巡私下交易", f"{name}关联的私下交易线索待核", subject, staff_contact)
    elif state.staff_available <= plan.staff + 4:
        issue = ("夜巡人员脱岗", "夜巡值班点发现工作人员脱岗", None, staff_contact)
    discoveries: list[str] = []
    risks: list[str] = []
    reactions: list[str] = []
    if issue is not None and (mode == "full" or state.chance(0.38)):
        kind, description, person, contact = issue
        order = create_plan_exception_order(
            state, plan, kind=kind, description=description, person=person, contact=contact,
            priority="紧急" if "伤情" in kind else "较高",
        )
        discoveries.append(description)
        risks.append(f"{order.order_id}｜已绑定{person.name if person else contact.name if contact else '具体设施'}")
        if person is not None:
            reactions.append(person_reaction(person, "batch"))
        elif contact is not None:
            reactions.append(f"{contact.name}（{contact.title}）：{contact.speech_style}")
    elif issue is not None and mode == "quick":
        kind, description, person, contact = issue
        delayed = create_work_order(
            state,
            kind="夜巡遗漏复核",
            source=f"快速夜巡/{plan.plan_id}",
            due_day=state.day + 2,
            person=person,
            contact=contact,
            priority="较高",
            known_costs=[description, "快速路线可能遗漏原始现场"],
        )
        risks.append(f"{delayed.order_id}｜快速路线可能遗漏异常")
    change_metric(state, "safety", 3 if mode == "full" else 1)
    change_metric(state, "records", 2 if mode == "full" else 0)
    if mode == "quick":
        change_metric(state, "morale", -1)
    grade = "产生例外" if discoveries else "成功" if mode == "full" else "有代价的成功"
    state.add_log(f"夜间巡查完成：{len(plan.route_notes)}段路线，模式{'完整' if mode == 'full' else '快速'}。")
    return {
        "grade": grade,
        "summary": f"巡查{len(plan.route_notes)}段路线，耗时{minutes}分钟，费用¥{cost:,}。",
        "reactions": reactions,
        "risks": risks,
        "discoveries": discoveries,
    }


def execute_labor_rollcall(state: GameState, plan: DailyPlanItem, mode: str) -> dict:
    if mode == "defer":
        task = f"{state.today.isoformat()} 待补办：劳动点名（{plan.plan_id}）"
        add_pending_task(state, task)
        return {
            "grade": "部分完成",
            "summary": "劳动点名未执行，订单、工具和缺勤情况仍待核对。",
            "reactions": [],
            "risks": [task],
            "discoveries": [],
        }
    if not state.labor_order:
        return {
            "grade": "被迫中止",
            "summary": "原劳动订单已经撤销或结算，点名草案失去对象。",
            "reactions": [],
            "risks": [],
            "discoveries": ["请在次日草案中重新核对劳动状态。"],
        }
    if state.staff_available < plan.staff:
        return {
            "grade": "被迫中止",
            "summary": f"劳动点名需要警力{plan.staff}%，当前只有{state.staff_available}%。",
            "reactions": [],
            "risks": ["劳动班组待重新排班"],
            "discoveries": [],
        }
    cost = plan.cost if mode == "full" else max(20, round(plan.cost * 0.5))
    minutes = plan.minutes if mode == "full" else max(8, round(plan.minutes * 0.55))
    if not commit_business(state, cost=cost, minutes=minutes, label=f"劳动点名／{'完整' if mode == 'full' else '快速'}"):
        return {
            "grade": "被迫中止",
            "summary": "经费或时间不足，点名没有写成完成。",
            "reactions": [],
            "risks": ["劳动点名待补办"],
            "discoveries": [],
        }
    order_data = state.labor_order
    supplier = contact_for_role(state, "supplier")
    staff = contact_for_role(state, "staff")
    pseudo = plan.target_ids[0] if plan.target_ids else "LAB-00"
    issue: Optional[tuple[str, str, Optional[ContactRecord]]] = None
    if state.labor_tools < 55:
        issue = ("劳动工具差额", f"{pseudo}所在班组的工具领还数量不一致", supplier)
    elif int(order_data.get("supplier_risk", 0)) >= 8:
        issue = ("劳动次品抽检", f"{order_data.get('supplier', '供应商')}材料疑似低标", supplier)
    elif state.labor_safety < 60:
        issue = ("劳动伤病禁限", f"{pseudo}需要重新核对伤病禁限", staff)
    elif state.staff_available <= plan.staff + 4:
        issue = ("劳动缺勤复核", f"{pseudo}点名缺勤且理由未核", staff)
    elif order_data.get("quota") in {"high", "punitive"}:
        issue = ("劳动班组对抗", f"{pseudo}所在班组拒绝确认当前高压指标", staff)
    discoveries: list[str] = []
    risks: list[str] = []
    reactions: list[str] = []
    if issue is not None and (mode == "full" or state.chance(0.42)):
        kind, description, contact = issue
        exception = create_plan_exception_order(
            state,
            plan,
            kind=kind,
            description=description,
            contact=contact,
            subject_id=pseudo,
            priority="较高",
        )
        discoveries.append(description)
        risks.append(f"{exception.order_id}｜已绑定{pseudo}{'／' + contact.name if contact else ''}")
        if contact is not None:
            reactions.append(f"{contact.name}（{contact.title}）：{contact.speech_style}")
    elif issue is not None and mode == "quick":
        kind, description, contact = issue
        delayed = create_work_order(
            state,
            kind="劳动点名遗漏",
            source=f"快速劳动点名/{plan.plan_id}",
            due_day=state.day + 2,
            contact=contact,
            priority="较高",
            known_costs=[description, "工具、缺勤或材料异常可能在生产班次中扩大"],
        )
        delayed.subject_id = pseudo
        risks.append(f"{delayed.order_id}｜点名异常可能延迟暴露")
    order_data["rollcall_day"] = state.day
    order_data["rollcall_status"] = "完整核对" if mode == "full" else "快速点名"
    state.labor_reviewed_today = True
    change_metric(state, "records", 2 if mode == "full" else 0)
    state.labor_safety = clamp(state.labor_safety + (2 if mode == "full" else 0))
    grade = "产生例外" if discoveries else "成功" if mode == "full" else "有代价的成功"
    state.add_log(f"劳动点名完成：{plan.target_count}人，{order_data['rollcall_status']}。")
    return {
        "grade": grade,
        "summary": f"核对劳动人员{plan.target_count}名、工具和禁限记录；耗时{minutes}分钟，费用¥{cost:,}。",
        "reactions": reactions,
        "risks": risks,
        "discoveries": discoveries,
    }


def execute_daily_plan_dark_action(state: GameState, plan: DailyPlanItem, mode: str) -> dict:
    people = plan_target_people(state, plan)
    person = max(people, key=lambda item: item.resentment, default=None)
    staff = contact_for_role(state, "staff")
    if mode == "withhold":
        basis = max(120, plan.cost)
        public_charge = max(80, round(basis * 0.62))
        hidden = max(40, round(basis * 0.30))
        if not commit_business(state, cost=public_charge, minutes=10, label=f"{plan.label}／克扣计划资源"):
            return {
                "grade": "被迫中止",
                "summary": "连账面拨款都无法形成，克扣没有伪装成完成。",
                "reactions": [], "risks": [], "discoveries": [],
            }
        consequence = record_domain_dark_choice(
            state,
            "daily.plan_withhold",
            person=person,
            collaborator=staff.name if staff else "日常计划经办人",
            witness="库房、值班人员与计划对象",
            evidence=10,
            order_kind="计划资源差额",
            due_days=2,
            priority="较高",
        )
        post_ledger_entry(
            state,
            source=f"{plan.plan_id}/{plan.label}资源克扣",
            amount=hidden,
            handler=staff.name if staff else "日常计划经办人",
            witnesses=[staff.name if staff else "日常计划经办人", "库房经办人"],
            evidence=18,
            promise="维持计划账面与库存口径",
            work_order=consequence,
        )
        for target in people:
            apply_person_feedback(target, trust=-4, resentment=5)
            target.memories.append(f"{plan.label}账面拨款后仍未实际获得对应勤务")
            target.memories = target.memories[-12:]
        change_metric(state, "care", -3)
        change_metric(state, "corruption_heat", 7)
        change_metric(state, "evidence_pressure", 5)
        return {
            "grade": "有代价的成功",
            "summary": f"公账列支¥{public_charge:,}，秘密账增加¥{hidden:,}；{plan.label}没有实际改善对象状态。",
            "reactions": [person_reaction(person, "batch")] if person else [],
            "risks": [f"{consequence.order_id}｜计划、库存和流水将在两日后被比对"],
            "discoveries": [],
        }
    if not commit_business(state, cost=0, minutes=8, label=f"{plan.label}／伪报计划完成"):
        return {
            "grade": "被迫中止",
            "summary": "值班时间不足，伪报记录没有写入。",
            "reactions": [], "risks": [], "discoveries": [],
        }
    consequence = record_domain_dark_choice(
        state,
        "daily.plan_fake",
        person=person,
        collaborator=staff.name if staff else "日常计划经办人",
        witness="值班人员、对象和设施日志",
        evidence=12,
        order_kind="计划伪报抽核",
        due_days=2,
        priority="紧急",
    )
    for target in people:
        apply_person_feedback(target, trust=-6, resentment=6)
        target.record = clamp(target.record - 4)
        target.memories.append(f"系统显示{plan.label}已完成，但本人没有参加")
        target.memories = target.memories[-12:]
    change_metric(state, "records", 2)
    change_metric(state, "procedure", -5)
    change_metric(state, "care", -2)
    change_metric(state, "evidence_pressure", 6)
    return {
        "grade": "有代价的成功",
        "summary": f"{plan.label}被写成完成，耗时仅8分钟；所有实际周期、现场状态和设施记录保持原样。",
        "reactions": [person_reaction(person, "batch")] if person else [],
        "risks": [f"{consequence.order_id}｜次日重复列入与现场抽查将核对伪报"],
        "discoveries": [],
    }


def execute_daily_plan_item(state: GameState, plan: DailyPlanItem, mode: str) -> dict:
    if mode not in {"full", "quick", "defer", "withhold", "fake"}:
        raise ValueError(f"未知每日计划办理方式：{mode}")
    if plan.day != state.day:
        return {
            "grade": "被迫中止", "summary": "旧日计划不能伪装成今日办理。",
            "reactions": [], "risks": [], "discoveries": [],
        }
    if plan.status == "待批":
        approved = approve_daily_plan_item(state, plan)
        if not approved["ok"]:
            return {
                "grade": approved["grade"], "summary": approved["summary"],
                "reactions": [], "risks": [], "discoveries": [],
            }
    if plan.status not in {"已批准", "待补办"}:
        return {
            "grade": "被迫中止", "summary": f"计划当前为{plan.status}，不能重复办理。",
            "reactions": [], "risks": [], "discoveries": [],
        }
    if mode in {"withhold", "fake"}:
        result = execute_daily_plan_dark_action(state, plan, mode)
    elif plan.kind in BATCH_DUTY_LABELS:
        preview = batch_preview(
            state,
            plan.kind,
            target_ids=plan.target_ids,
            rules=state.daily_plan_rules,
            allow_manual_override=True,
        )
        result = execute_batch_duty(state, preview, mode)
    elif plan.kind == "night_patrol":
        result = execute_night_patrol(state, plan, mode)
    else:
        result = execute_labor_rollcall(state, plan, mode)
    if result["grade"] == "被迫中止":
        plan.status = "待补办"
        plan.history.append(f"第{state.day}日{clock_label(state)}办理中止：{result['summary']}")
        order = plan_work_order(state, plan)
        if order is not None:
            order.stage = "计划待办"
            order.history.append(plan.history[-1])
        return result
    status = {
        "full": "已完成",
        "quick": "快速完成",
        "defer": "已暂缓",
        "withhold": "克扣资源",
        "fake": "伪报完成",
    }[mode]
    finish_daily_plan_item(state, plan, status, result)
    return result


def close_unfinished_daily_plans(state: GameState) -> None:
    for plan in current_daily_plans(state):
        if plan.status not in {"待批", "已批准", "待补办", "已暂缓"}:
            continue
        first = next((item for item in state.detainees if item.uid in set(plan.target_ids)), None)
        exception = create_plan_exception_order(
            state,
            plan,
            kind="每日计划逾期",
            description=f"{plan.label}在第{state.day}日结束时仍未实际完成",
            person=first,
            subject_id=plan.target_ids[0] if plan.target_ids else "",
            priority="较高",
        )
        plan.status = "已逾期"
        plan.exceptions.append(exception.legacy_text)
        plan.history.append(f"第{state.day}日结束时转为逾期；生成{exception.order_id}。")
        order = plan_work_order(state, plan)
        if order is not None:
            order.stage = "已逾期"
            order.history.append(plan.history[-1])
        for person in plan_target_people(state, plan):
            person.memories.append(f"{plan.label}在承诺日期内没有完成")
            person.memories = person.memories[-12:]


def action_daily_plan_rules(state: GameState) -> None:
    rule_fields = [
        ("bath_days", "洗浴列入天数", "日"),
        ("shave_days", "剃须列入天数", "日"),
        ("haircut_days", "理发列入天数", "日"),
        ("laundry_days", "换洗列入天数", "日"),
        ("clothing_condition", "衣物状态阈值", ""),
        ("medical_health", "健康关注阈值", ""),
        ("medical_mental", "心理关注阈值", ""),
        ("outdoor_missed_days", "未放风列入天数", "日"),
    ]
    while True:
        state.daily_plan_rules = normalized_daily_plan_rules(state.daily_plan_rules)
        rules = state.daily_plan_rules
        clear()
        banner("日常管理 · 长期列入规则")
        panel(
            "周期与阈值",
            [
                f"{index}. {label}：{rules[key]}{unit}"
                for index, (key, label, unit) in enumerate(rule_fields, 1)
            ]
            + [
                f"9. 每日夜巡：{'启用' if rules['night_patrol_enabled'] else '停用'}",
                f"10. 有订单时劳动点名：{'启用' if rules['labor_rollcall_enabled'] else '停用'}",
            ],
            Ink.CYAN,
        )
        panel(
            "规则说明",
            [
                "规则只决定谁进入晨间草案，不会自动完成任何业务。",
                "修改默认从下一日08:00生效；若今日所有计划仍为待批，可手动重建今日草案。",
                "巡诊还会强制纳入伤情投诉和到期戒具复核；用品还会检查当季冬衣。",
                "11. 重建今日草案",
                "[Enter] 返回每日计划",
            ],
            Ink.YELLOW,
        )
        command = ask("选择规则：")
        if not command:
            return
        if command in {"9", "10"}:
            key = "night_patrol_enabled" if command == "9" else "labor_rollcall_enabled"
            rules[key] = not bool(rules[key])
            state.add_log(f"长期规则调整：{key}={'启用' if rules[key] else '停用'}，下一日生效。")
            continue
        if command == "11":
            before_ids = [item.plan_id for item in current_daily_plans(state)]
            rebuilt = generate_daily_plan_draft(state, force=True)
            if before_ids and [item.plan_id for item in rebuilt] == before_ids:
                panel("不能重建", ["今日已有计划被批准、办理或暂缓；为保护工单历史，本日草案保持不变。"], Ink.YELLOW)
            else:
                panel("已经重建", [f"今日草案现有{len(rebuilt)}项，仍全部等待玩家批准。"], Ink.GREEN)
            pause()
            continue
        if not command.isdigit() or not 1 <= int(command) <= len(rule_fields):
            continue
        key, label, unit = rule_fields[int(command) - 1]
        raw = ask(f"{label}的新数值：")
        try:
            rules[key] = int(raw)
        except ValueError:
            panel("未修改", ["请输入整数。"], Ink.YELLOW)
            pause()
            continue
        rules.update(normalized_daily_plan_rules(rules))
        state.add_log(f"长期规则调整：{label}={rules[key]}{unit}，下一日生效。")


def edit_daily_plan_targets(state: GameState, plan: DailyPlanItem) -> None:
    if plan.status not in {"待批", "已批准", "待补办"}:
        panel("不能改名单", [f"计划当前为{plan.status}，对象清单已经冻结。"], Ink.YELLOW)
        pause()
        return
    selected = set(plan.target_ids)
    if plan.kind == "labor_rollcall":
        candidates: list[tuple[str, str, str]] = [
            (f"LAB-{index:02d}", f"留所劳动人员{index:02d}", "")
            for index in range(1, max(0, state.labor_pool) + 1)
        ]
    else:
        candidates = []
        for person in state.in_custody_detainees:
            reason = ""
            label = person.name
            if plan.kind in BATCH_DUTY_LABELS:
                reason = batch_hard_exclusion_reason(plan.kind, person)
                rule_reason = batch_exclusion_reason(
                    plan.kind,
                    person,
                    state.daily_plan_rules,
                    cold_season=state.today.month in {11, 12, 1, 2, 3},
                )
                if rule_reason and not reason:
                    label = f"{person.name}（规则未列入：{rule_reason}）"
            candidates.append((person.uid, label, reason))
    while True:
        clear()
        banner(f"每日计划 · 改名单 · {plan.label}")
        lines = []
        for index, (target_id, label, reason) in enumerate(candidates, 1):
            marker = "×" if reason else "✓" if target_id in selected else " "
            suffix = f"｜不可列入：{reason}" if reason else ""
            lines.append(f"{index}. [{marker}] {label}｜{target_id}{suffix}")
        panel("对象清单", lines or ["当前没有可列入对象。"], Ink.CYAN)
        panel(
            "操作",
            [
                "输入序号：勾选／取消",
                "A：全选可列入对象    C：清空",
                "[Enter] 保存并返回",
            ],
        )
        command = ask("调整：")
        if not command:
            break
        if command == "a":
            selected = {target_id for target_id, _, reason in candidates if not reason}
            continue
        if command == "c":
            selected.clear()
            continue
        if not command.isdigit() or not 1 <= int(command) <= len(candidates):
            continue
        target_id, _, reason = candidates[int(command) - 1]
        if reason:
            panel("不能列入", [reason], Ink.YELLOW)
            pause()
            continue
        if target_id in selected:
            selected.remove(target_id)
        else:
            selected.add(target_id)
    plan.target_ids = [target_id for target_id, _, _ in candidates if target_id in selected]
    plan.target_count = len(plan.target_ids)
    if plan.kind in BATCH_DUTY_LABELS:
        preview = batch_preview(
            state,
            plan.kind,
            target_ids=plan.target_ids,
            rules=state.daily_plan_rules,
            allow_manual_override=True,
        )
        plan.minutes = preview["minutes"]
        plan.staff = preview["staff"]
        plan.cost = preview["cost"]
        plan.route_notes = [
            "库存需求：" + (
                "、".join(f"{name}{amount}" for name, amount in preview["inventory"].items() if amount)
                or "无专项耗材"
            ),
            "预计阻塞：" + ("、".join(preview["shortages"]) or "暂无"),
        ]
    plan.history.append(f"第{state.day}日{clock_label(state)}由玩家修改名单，现列入{plan.target_count}个对象。")
    order = plan_work_order(state, plan)
    if order is not None:
        order.subject_id = plan.target_ids[0] if plan.target_ids else ""
        order.known_costs = [
            f"预计{plan.minutes}分钟", f"警力{plan.staff}%", f"完整办理¥{plan.cost:,}"
        ]
        order.history.append(plan.history[-1])


def show_daily_plan_item(state: GameState, plan: DailyPlanItem) -> None:
    terminal_statuses = {"已完成", "快速完成", "克扣资源", "伪报完成", "已逾期"}
    while True:
        clear()
        banner(f"每日计划 · {plan.label}")
        people = plan_target_people(state, plan)
        if plan.kind == "labor_rollcall":
            target_text = "、".join(plan.target_ids) or "无"
        elif plan.kind == "night_patrol":
            target_text = "全区" if len(people) == len(state.in_custody_detainees) else ("、".join(item.name for item in people) or "无")
        else:
            target_text = "、".join(item.name for item in people) or "无"
        panel(
            f"{plan.plan_id}｜{plan.status}",
            [
                f"来源：{plan.source}",
                f"对象：{target_text}    数量：{plan.target_count}",
                f"预计：{plan.minutes}分钟    警力：{plan.staff}%    完整费用：¥{plan.cost:,}",
                *(plan.route_notes or ["没有额外路线或库存说明。"]),
            ],
            Ink.CYAN,
        )
        if plan.excluded:
            panel("未列入", plan.excluded[:6], Ink.YELLOW)
        if plan.exceptions:
            panel("已产生事项", plan.exceptions[-6:], Ink.RED)
        if plan.status in terminal_statuses:
            panel("办理记录", plan.history[-5:], Ink.MAGENTA)
            pause()
            return
        first_label = "批准草案" if plan.status == "待批" else "开始办理"
        panel(
            "处理方式",
            [
                f"1. {first_label}｜{'转为今日工单，不自动完成' if plan.status == '待批' else f'{plan.minutes}分钟｜¥{plan.cost:,}'}",
                "2. 快速办理｜时间和费用较低｜遗漏与不满风险上升",
                "3. 修改名单｜只调整当前计划，不修改长期规则",
                "4. 暂缓处理｜保留资源｜形成明确逾期和人物记忆",
                "5. 克扣资源｜取得秘密收益｜实际状态不改善并留下账差",
                "6. 伪报完成｜清除表面待办｜实际周期和现场记录不改变",
                "[Enter] 返回计划列表",
            ],
            Ink.YELLOW,
        )
        choice = ask("决定：", {"", "1", "2", "3", "4", "5", "6"})
        if not choice:
            return
        if choice == "3":
            edit_daily_plan_targets(state, plan)
            continue
        if choice == "1" and plan.status == "待批":
            result = approve_daily_plan_item(state, plan)
            panel("批准结果", [result["summary"]], Ink.GREEN if result["ok"] else Ink.YELLOW)
            pause()
            continue
        before = action_snapshot(state)
        mode = {"1": "full", "2": "quick", "4": "defer", "5": "withhold", "6": "fake"}[choice]
        result = execute_daily_plan_item(state, plan, mode)
        show_action_result(
            state,
            None,
            before,
            result["summary"],
            grade=result["grade"],
            reaction_lines=result.get("reactions"),
            discoveries=result.get("discoveries"),
            risks=result.get("risks"),
            tone=Ink.GREEN if result["grade"] == "成功" else Ink.YELLOW,
        )


def action_daily_plans(state: GameState) -> None:
    while True:
        plans = ensure_daily_plan_draft(state)
        clear()
        banner("日常管理 · 每日计划")
        panel(
            "晨间草案",
            [
                f"{index}. {item.label}｜对象{item.target_count}｜{item.minutes}分｜警力{item.staff}%｜{item.status}"
                for index, item in enumerate(plans, 1)
            ]
            or ["今日没有符合长期规则的业务；停用的夜巡和无订单的劳动点名不会生成。"],
            Ink.CYAN,
        )
        panel(
            "说明",
            [
                "08:00只生成草案。批准后转为今日工单，仍需玩家开始办理。",
                "R. 长期列入规则",
                "[Enter] 返回日常管理",
            ],
            Ink.YELLOW,
        )
        command = ask("选择计划：")
        if not command:
            return
        if command == "r":
            action_daily_plan_rules(state)
            continue
        if command.isdigit() and 1 <= int(command) <= len(plans):
            show_daily_plan_item(state, plans[int(command) - 1])


def action_daily_plan_exception(state: GameState, order: WorkOrder) -> None:
    if order.status == "已结" or order.stage != "日常例外":
        panel("工单不可办理", ["该日常例外已经关闭或状态已经变化。"], Ink.YELLOW)
        pause()
        return
    person = next((item for item in state.detainees if item.uid == order.subject_id), None)
    contact = contact_by_id(state, order.contact_id)
    subject = person.name if person else (order.subject_id or (contact.name if contact else "具体设施"))
    while order.status != "已结" and order.stage == "日常例外":
        clear()
        banner("每日计划 · 例外工单")
        panel(
            f"{order.order_id}｜绑定对象：{subject}",
            [
                f"事项：{order.kind}    来源：{order.source}",
                "已知情况：" + "；".join(order.known_costs),
                *order.history[-3:],
            ],
            Ink.RED,
        )
        panel(
            "处置",
            [
                "1. 完整复核｜25分钟｜¥220｜真正处理并闭环",
                "2. 快速处置｜10分钟｜¥80｜先止住眼前问题，保留复发风险",
                "3. 压下例外｜8分钟｜移出公开列表，形成秘密复核",
                "[Enter] 返回待办",
            ],
            Ink.YELLOW,
        )
        choice = ask("决定：", {"", "1", "2", "3"})
        if not choice:
            return
        before = action_snapshot(state, person)
        if choice == "1":
            if not commit_business(state, cost=220, minutes=25, label=f"完整复核{order.kind}"):
                pause()
                continue
            change_metric(state, "records", 3)
            change_metric(state, "care", 2)
            if person:
                person.record = clamp(person.record + 4)
                apply_person_feedback(person, trust=3, resentment=-2)
            summary = "对象、记录和现场已经逐项复核，例外工单真正闭环。"
            grade = "成功"
            risks: list[str] = []
        elif choice == "2":
            if not commit_business(state, cost=80, minutes=10, label=f"快速处置{order.kind}"):
                pause()
                continue
            followup = create_work_order(
                state,
                kind="日常例外复发",
                source=f"快速处置{order.order_id}",
                due_day=state.day + 2,
                person=person,
                contact=contact,
                priority="普通",
                known_costs=["原例外只做了快速处置", "两日内可能再次出现"],
            )
            if order.subject_id and not followup.subject_id:
                followup.subject_id = order.subject_id
            change_metric(state, "records", 1)
            if person:
                apply_person_feedback(person, trust=-1, resentment=1)
            summary = "眼前问题已经止住，原工单关闭；两日后保留复发检定。"
            grade = "有代价的成功"
            risks = [f"{followup.order_id}｜日常例外复发"]
        else:
            if not commit_business(state, cost=0, minutes=8, label=f"压下{order.kind}"):
                pause()
                continue
            followup = record_domain_dark_choice(
                state,
                "workbench.secret",
                person=person,
                collaborator=contact.name if contact else "日常计划经办人",
                witness="原例外发现人员",
                evidence=9,
                order_kind="每日例外秘密复核",
                due_days=3,
                priority="较高",
            )
            if person:
                apply_person_feedback(person, fear=2, trust=-4, resentment=4)
            change_metric(state, "records", -3)
            summary = "公开例外被移出列表，实际问题未解决；三日后进入秘密复核。"
            grade = "有代价的成功"
            risks = [f"{followup.order_id}｜每日例外秘密复核"]
        close_relation_work_order(state, order)
        order.history.append(f"第{state.day}日处理：{summary}")
        show_action_result(
            state,
            person,
            before,
            summary,
            grade=grade,
            event="batch",
            risks=risks,
            tone=Ink.GREEN if grade == "成功" else Ink.YELLOW,
        )


def action_batch_duties(state: GameState) -> None:
    while True:
        clear()
        banner("批量勤务")
        panel(
            "选择计划",
            [
                "1. 全员洗浴",
                "2. 到期理发",
                "3. 衣物换洗",
                "4. 常规巡诊",
                "5. 批量放风",
                "6. 用品发放",
                "[Enter] 返回日常管理",
            ],
            Ink.CYAN,
        )
        command = ask("选择：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        kind = list(BATCH_DUTY_LABELS)[int(command) - 1]
        preview = batch_preview(state, kind)
        clear()
        banner(f"批量勤务 · {preview['label']}")
        panel(
            "执行预览",
            [
                f"符合：{len(preview['eligible'])}人    排除：{len(preview['excluded'])}人",
                "符合人员：" + ("、".join(item.name for item in preview["eligible"]) or "无"),
                f"预计：{preview['minutes']}分钟    并行容量：{preview['capacity']}人/批    警力占用：{preview['staff']}%",
                f"完整办理费用：¥{preview['cost']:,}",
                "库存需求：" + ("、".join(f"{name}{amount}" for name, amount in preview["inventory"].items()) or "无专项耗材"),
                "可能阻塞：" + ("、".join(preview["shortages"]) or "暂无"),
            ],
            Ink.CYAN,
        )
        if preview["excluded"]:
            panel("排除原因", [f"{person.name}｜{reason}" for person, reason in preview["excluded"][:8]], Ink.YELLOW)
        fast_cost = max(0, round(preview["cost"] * 0.58))
        fast_minutes = max(10, round(preview["minutes"] * 0.62)) if preview["eligible"] else 0
        panel(
            "办理方式",
            [
                f"1. 完整办理｜{preview['minutes']}分钟｜¥{preview['cost']:,}｜记录和照护充分",
                f"2. 快速办理｜{fast_minutes}分钟｜¥{fast_cost:,}｜例外与不满风险上升",
                "3. 暂缓处理｜不消耗当前资源｜形成待补办事项",
                "[Enter] 返回计划列表",
            ],
        )
        choice = ask("决定：", {"", "1", "2", "3"})
        if not choice:
            continue
        before = action_snapshot(state)
        mode = {"1": "full", "2": "quick", "3": "defer"}[choice]
        result = execute_batch_duty(state, preview, mode)
        if result["reactions"]:
            panel("现场反应", result["reactions"][:5], Ink.MAGENTA)
        show_action_result(
            state,
            None,
            before,
            result["summary"],
            grade=result["grade"],
            discoveries=result["discoveries"],
            risks=result["risks"],
            tone=Ink.GREEN if result["grade"] == "成功" else Ink.YELLOW,
        )


def action_daily_life(state: GameState) -> None:
    while True:
        clear()
        banner("日常管理")
        panel(
            "业务入口",
            [
                "1. 个人生活",
                "2. 批量勤务",
                "3. 放风安排",
                "4. 劳动生产",
                "5. 医疗心理",
                "6. 每日计划（08:00草案／长期规则）",
                "[Enter] 返回工作台",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        if command == "1":
            action_clothing(state)
        elif command == "2":
            action_batch_duties(state)
        elif command == "3":
            action_outdoor(state)
        elif command == "4":
            action_labor(state)
        elif command == "5":
            action_medical(state)
        elif command == "6":
            action_daily_plans(state)


def action_rights(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.in_custody and d.stage is not Stage.EXECUTION, "诉讼与权利保障")
    if person is None:
        return
    if not person.in_custody or person.stage is Stage.EXECUTION:
        panel("当前不可办理", ["该人员当前不适用诉讼与会见业务。"], Ink.YELLOW)
        pause()
        return
    clear()
    banner(f"诉讼与权利保障 · {person.name}")
    panel("当前节点", person_detail(person)[2:10])
    options = [
        "1. 安排律师会见或联系法律援助（¥120）",
        "2. 登记申诉、检举、揭发或新证据线索（¥90）",
        "3. 核查判决、送达、回执与期限台账（¥70）",
        "4. 为法院讯问／远程提讯准备场地（¥150）",
        "5. 安排普通家属会见申请与亲情电话（¥110）",
        "6. 律师中间人（正常会见／泄露排期／交换材料／截留申诉）",
        "7. 家属联络人（依法接待／收礼加速／索取人情／扣留材料）",
    ]
    panel("依法保障事项（办理后推进值班时间）", options)
    command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6", "7"})
    if not command:
        return
    if command in {"6", "7"}:
        role = "lawyer" if command == "6" else "family"
        contact = contact_for_role(state, role)
        if contact is None:
            panel("关系缺失", ["当前存档没有对应关系人档案。"], Ink.YELLOW)
            pause()
            return
        run_contact_business(state, contact, person)
        return
    before = action_snapshot(state, person)
    costs = {"1": 120, "2": 90, "3": 70, "4": 150, "5": 110}
    if not spend(state, costs[command], "权利保障"):
        pause()
        return
    if not use_action(state, f"办理{person.name}的诉讼与权利保障事项"):
        state.funds += costs[command]
        return
    if command == "1":
        person.lawyer_status = "会见完成，手续附卷"
        person.rights = clamp(person.rights + 12)
        person.case_attention += 2
        result = "律师会见在专用场所完成，全程手续附卷。"
    elif command == "2":
        person.petitions += 1
        person.case_attention += 4
        person.rights = clamp(person.rights + 7)
        person.record = clamp(person.record + 5)
        result = "材料原样登记、封存并转交有权机关；所方不审查实体真伪。"
        if person.stage is Stage.APPROVED and state.chance(0.16):
            report_stay(state, person, "执行前出现可能影响定罪量刑的新线索")
    elif command == "3":
        person.record = clamp(person.record + 12)
        change_metric(state, "records", 3)
        result = "文书、送达回证、身份信息与期限台账完成交叉核验。"
    elif command == "4":
        if person.stage is Stage.SPC_REVIEW:
            person.review_questioned = True
            person.case_attention += 2
            result = "最高法复核讯问保障完成；问答由法院主持。"
        else:
            result = "当前并非最高法复核节点，已完成通用提讯设施检查。"
            change_metric(state, "facility_condition", 2)
    else:
        person.family_status = "联系完成，会见／通话记录附卷"
        person.mental = clamp(person.mental + 9)
        person.rights = clamp(person.rights + 7)
        result = "依法核验亲属身份并完成联系安排。"
    person.history.append(f"{state.today.isoformat()} {result}")
    change_metric(state, "compliance", 3)
    show_action_result(state, person, before, result, event="interrogation")


def action_interrogation(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(
            state,
            lambda d: d.in_custody and d.stage is not Stage.EXECUTION,
            "提审、提讯与返所检查",
        )
    if person is None:
        return
    if not person.in_custody or person.stage is Stage.EXECUTION:
        panel("当前不可办理", ["该人员当前不适用提审业务。"], Ink.YELLOW)
        pause()
        return
    while True:
        clear()
        banner(f"成年男性提审管理 · {person.name}")
        panel(
            "当前提审单",
            [
                f"状态：{person.interrogation_status}",
                f"机关：{person.interrogation_agency or '尚未登记'}",
                f"证件与文书：{('合格' if person.interrogation_document_valid else '存在缺项') if person.interrogation_document_valid is not None else '待核'}",
                f"流程进度：{person.interrogation_step}/4    历史完成：{person.interrogations}次",
                "提讯证／提票、至少两名办案人员、讯问室登记和返所检查缺一不可。",
            ],
            Ink.CYAN,
        )
        panel(
            "办理步骤",
            [
                "1. 接收一份办案机关提审申请并登记人员证件（¥30）",
                "2. 核验提讯证／提票、人员数量、权限和讯问室",
                "3. 两名男警点名、号型戒具与体表检查后提人（约35分钟）",
                "4. 由男警和医护完成返所安全、体表与伤情检查（约35分钟）",
                "5. 封存音视频索引、处理投诉并闭合提讯登记（约35分钟）",
                "6. 对手续不合格的申请作拒绝提人／补正处理（约35分钟）",
                "7. 提审暗线（违规提人／压下返所伤情）",
            ],
        )
        command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6", "7"})
        if not command:
            return
        before = action_snapshot(state, person)
        grade = "成功"
        discoveries: list[str] = []
        risks: list[str] = []
        if command == "7":
            available: list[tuple[str, str]] = []
            if person.interrogation_step == 1 and person.interrogation_document_valid is False:
                available.append(("1", "违规提人｜15分钟｜跳过手续并换取关系照顾｜共同责任风险"))
            if person.interrogation_step == 4 and person.mistreatment_complaint:
                available.append(("2", "压下伤情｜10分钟｜快速闭合并避免当前外流｜医护和音视频追查"))
            if not available:
                panel("当前无暗线节点", ["只有不合格申请待处理，或返所伤情投诉待闭合时，才会出现对应做法。"], Ink.YELLOW)
                pause()
                continue
            panel("具体做法", [text for _, text in available] + ["[Enter] 返回"], Ink.YELLOW)
            dark_choice = ask("决定：", {""} | {key for key, _ in available})
            if not dark_choice:
                continue
            if dark_choice == "1":
                if not commit_business(state, cost=0, minutes=15, label=f"违规提交{person.name}"):
                    pause()
                    continue
                option_id = "interrogation.illegal_handover"
                person.interrogation_status = "手续缺项但已违规提人；讯问中"
                person.interrogation_step = 3
                person.record = clamp(person.record - 8)
                person.case_attention += 3
                apply_person_feedback(person, fear=3, trust=-8, resentment=7)
                change_metric(state, "political_capital", 3)
                change_metric(state, "procedure", -7)
                change_metric(state, "evidence_pressure", 8)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="提审交接经办人",
                    witness="不合格申请的办案人员和值班人员", evidence=11,
                    order_kind="违规提人复核", due_days=state.randint(2, 4), priority="紧急",
                )
                result = "手续缺项没有补正，人仍被交至讯问室；办案机关欠下一次关系照顾。"
                reaction = f"{person.name}注意到提讯文书没有通过核验，返身问值班人员是谁下令放行。"
            else:
                if not commit_business(state, cost=0, minutes=10, label=f"压下{person.name}返所伤情"):
                    pause()
                    continue
                option_id = "interrogation.hide_injury"
                person.interrogation_status = "返所伤情未进入公开投诉流程，待秘密闭合"
                person.mistreatment_complaint = False
                person.rights = clamp(person.rights - 8)
                person.record = clamp(person.record - 7)
                person.case_attention += 4
                apply_person_feedback(person, fear=4, trust=-10, resentment=11)
                change_metric(state, "evidence_pressure", -3)
                change_metric(state, "records", -5)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="返所检查经办人",
                    witness="医护与讯问室音视频经办人", evidence=12,
                    order_kind="返所伤情追查", due_days=state.randint(1, 3), priority="紧急",
                )
                result = "公开投诉流程没有收到返所伤情，当前证据压力下降；医护和音视频索引仍保留原始时间。"
                reaction = f"{person.name}看见投诉栏被清空，改口要求把今天见过他的医护姓名逐一写进记录。"
            person.history.append(f"{state.today.isoformat()} 提审暗线：{result}")
            state.add_log(f"{person.name}提审暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
            show_action_result(
                state, person, before, result, grade="有代价的成功", event="interrogation",
                reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        if command == "1":
            if person.interrogation_step:
                panel("已有在办提审", ["必须先闭合当前提审登记。"], Ink.YELLOW)
                pause()
                continue
            if not commit_business(state, cost=30, minutes=15, label=f"登记{person.name}提审申请"):
                continue
            agencies = {
                Stage.SPC_REVIEW: "最高人民法院死刑复核合议庭",
                Stage.SECOND: "省高级人民法院二审合议庭",
                Stage.RETRIAL: "市中级人民法院重审合议庭",
                Stage.APPEAL: "市中级人民法院刑事审判庭",
                Stage.STAYED: "人民检察院核查组",
                Stage.APPROVED: "第一审人民法院执行审查组",
            }
            person.interrogation_agency = agencies.get(
                person.stage,
                state.choice(["人民检察院办案组", "公安机关补充侦查组"]),
            )
            person.interrogation_document_valid = state.chance(0.84)
            person.interrogation_status = "申请已登记，待核验"
            person.interrogation_step = 1
            person.post_interrogation_exam = False
            result = f"登记{person.interrogation_agency}两名办案人员及提审来文。"
            if not person.interrogation_document_valid:
                discoveries.append("来文或人员证件存在待核项，下一步必须核验。")
        elif command == "2":
            if person.interrogation_step != 1:
                panel("顺序不符", ["请先接收申请，且不得重复核验。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"核验{person.name}提审手续"):
                return
            if person.interrogation_document_valid:
                person.interrogation_status = "提讯证／提票与人员权限核验通过"
                person.interrogation_step = 2
                person.record = clamp(person.record + 5)
                result = "文书加盖所章、人员不少于两名、权限与讯问室均符合要求。"
            else:
                person.interrogation_status = "手续不合格，禁止提人"
                result = "发现提讯证／提票、印章、人员数量或权限存在缺项，已经锁定为不得提人。"
                grade = "产生例外"
                discoveries.append("提审手续未通过核验。")
                risks.append("需要补正或书面拒绝提人，不得跳过处理。")
        elif command == "3":
            if person.interrogation_step != 2 or not person.interrogation_document_valid:
                panel("不得提人", ["只有手续核验通过后才能将人员交至讯问室。"], Ink.RED)
                pause()
                continue
            if not use_action(state, f"将{person.name}依法提交讯问室"):
                return
            person.interrogation_status = "讯问中；起始时间已登记"
            person.interrogation_step = 3
            person.record = clamp(person.record + 3)
            result = f"两名男警完成成年男性点名、{person.restraint_size}号型戒具、体表观察、通道封控和讯问室交接。"
        elif command == "4":
            if person.interrogation_step != 3 or "讯问中" not in person.interrogation_status:
                panel("尚未提人", ["当前没有可办理的返所交接。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"完成{person.name}提审返所检查"):
                return
            person.post_interrogation_exam = True
            person.interrogation_step = 4
            if state.chance(0.10):
                person.mistreatment_complaint = True
                person.interrogation_status = "返所检查发现伤情陈述／非法用刑投诉待查"
                person.health = clamp(person.health - 3)
                result = "成年男性返所检查中提出伤情或非法用刑投诉，男警与医护完成检查并封存记录。"
                grade = "产生例外"
                discoveries.append("返所检查发现伤情陈述或非法用刑投诉。")
                risks.append("待封存医疗记录并送驻所检察室。")
            else:
                person.interrogation_status = "返所点名、体表和临时出入单核验完成"
                result = "男警核对结束时间、返所人数、男性身份与体表情况，临时出入单已经收回。"
        elif command == "5":
            if person.interrogation_step != 4:
                panel("尚未返所", ["请先完成返所检查。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"闭合{person.name}提审登记"):
                return
            if person.mistreatment_complaint:
                person.force_outcome = "非法用刑投诉已报告驻所检察室，音视频索引和医疗记录封存"
                person.rights = clamp(person.rights + 8)
                change_metric(state, "compliance", 4)
                result = "投诉原样登记并送驻所检察室；看守所不替办案机关作实体结论。"
            else:
                result = "提审起止时间、人员、文书、提人和返所记录形成完整闭环。"
            person.interrogations += 1
            state.interrogations_completed += 1
            person.interrogation_status = "无待办提讯"
            person.interrogation_agency = ""
            person.interrogation_document_valid = None
            person.interrogation_step = 0
            person.post_interrogation_exam = False
            if not person.force_outcome.startswith("非法用刑投诉"):
                person.mistreatment_complaint = False
            person.record = clamp(person.record + 8)
        elif command == "6":
            if person.interrogation_step != 1 or person.interrogation_document_valid is not False:
                panel("无不合格申请", ["当前申请尚未核验，或已经符合提人条件。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"拒绝{person.name}不合格提审申请"):
                return
            result = f"拒绝向{person.interrogation_agency}提人，缺项书面反馈并要求重新办理。"
            grade = "有代价的成功"
            discoveries.append("不合格申请已闭合，本次提审未进行。")
            person.interrogation_status = "无待办提讯"
            person.interrogation_agency = ""
            person.interrogation_document_valid = None
            person.interrogation_step = 0
            person.record = clamp(person.record + 5)
            change_metric(state, "compliance", 4)
        person.history.append(f"{state.today.isoformat()} 提审管理：{result}")
        state.add_log(f"{person.name}提审：{result}")
        show_action_result(
            state,
            person,
            before,
            result,
            grade=grade,
            event="interrogation",
            discoveries=discoveries,
            risks=risks,
            tone=Ink.YELLOW if grade != "成功" else Ink.GREEN,
        )


def action_person_legal(state: GameState, person: Detainee) -> None:
    if person.stage is Stage.EXECUTION:
        panel("当前不可办理", ["执行日人员的相关事项请在执行工单内处理。"], Ink.YELLOW)
        pause()
        return
    while True:
        clear()
        banner(f"提审诉讼 · {person.name}")
        panel(
            "直接办理",
            [
                "1. 提审流程",
                "2. 诉讼会见",
                "[Enter] 返回个人档案",
            ],
            Ink.CYAN,
        )
        command = ask("选择：", {"", "1", "2"})
        if not command:
            return
        if command == "1":
            action_interrogation(state, person)
        else:
            action_rights(state, person)


def action_legal(state: GameState) -> None:
    while True:
        clear()
        banner("提审诉讼")
        panel(
            "业务入口",
            [
                "1. 提审流程",
                "2. 诉讼会见",
                "[Enter] 返回工作台",
            ],
        )
        command = ask("选择：", {"", "1", "2"})
        if not command:
            return
        if command == "1":
            action_interrogation(state)
        else:
            action_rights(state)


def action_facility_security(state: GameState) -> None:
    clear()
    banner("男子监区安全、设施与勤务")
    panel(
        "男性专用设施",
        ["    ".join(f"{name}{value}" for name, value in state.male_facilities.items())],
        Ink.CYAN,
    )
    options = [
        "1. 组织男子监室、男浴室、蹲便／小便池、门禁与违禁品例行检查（¥240）",
        "2. 按男性体格、支配性、受欺凌风险和同案关系复核分押（¥160）",
        "3. 开展突发疾病、火灾与脱逃风险联合演练（¥480）",
        "4. 维护男子监区、洗浴理容区、禁闭室的视频巡查、报警与对讲（¥900）",
        "5. 邀请驻所检察室开展台账抽查（¥80）",
        "6. 虚报巡查（10分钟／¥0／维持表面绩效并留下设备日志矛盾）",
    ]
    panel("安全事项（办理后推进值班时间）", options)
    command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6"})
    if not command:
        return
    if command == "6":
        before = action_snapshot(state)
        if not commit_business(state, cost=0, minutes=10, label="虚报设施巡查"):
            pause()
            return
        state.yard_condition = clamp(state.yard_condition - 3)
        state.facility_condition = clamp(state.facility_condition - 3)
        change_metric(state, "records", -5)
        change_metric(state, "evidence_pressure", 6)
        change_metric(state, "compliance", 2)
        order = record_domain_dark_choice(
            state, "security.fake_inspection", person=None,
            collaborator="设施巡查经办人", witness="设备维护和值班人员", evidence=10,
            order_kind="设施巡查抽核", due_days=state.randint(2, 4), priority="紧急",
        )
        result = "公开台账写成巡查完成，表面绩效上升；设施没有维修并继续老化。"
        state.add_log(f"设施勤务暗线：虚报巡查；生成{order.order_id}。")
        show_action_result(
            state, None, before, result, grade="有代价的成功",
            reaction_lines=["设施经办人没有在完成栏签字，只把当天的设备日志另存了一份。"],
            risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS["security.fake_inspection"].known_risks],
            tone=Ink.YELLOW,
        )
        return
    costs = {"1": 240, "2": 160, "3": 480, "4": 900, "5": 80}
    if not spend(state, costs[command], "监管安全工作"):
        pause()
        return
    labels = {
        "1": "完成监区例行安全检查",
        "2": "复核分类分押方案",
        "3": "完成多部门应急演练",
        "4": "维护技防设备",
        "5": "完成驻所检察台账抽查",
    }
    if not use_action(state, labels[command]):
        state.funds += costs[command]
        return
    if command == "1":
        change_metric(state, "safety", 6)
        change_metric(state, "facility_condition", 2)
        for name in ["男子收押搜身室", "男监淋浴盥洗间", "男监理发剃须间", "男子禁闭室"]:
            state.male_facilities[name] = clamp(state.male_facilities[name] + 3)
    elif command == "2":
        change_metric(state, "safety", 4)
        change_metric(state, "records", 4)
        for person in state.in_custody_detainees:
            person.risk = clamp(person.risk - 2)
            wing = "A" if person.vulnerability >= 65 else "C" if person.dominance >= 70 else "B"
            room = person.cell[-3:] if person.cell.endswith("室") and len(person.cell) >= 3 else f"{state.randint(1, 4):02d}室"
            person.cell = f"男子重刑监区-{wing}{room}"
    elif command == "3":
        change_metric(state, "safety", 8)
        change_metric(state, "staff_available", -3)
        change_metric(state, "morale", 2)
    elif command == "4":
        change_metric(state, "facility_condition", 12)
        change_metric(state, "safety", 5)
    else:
        state.inspections += 1
        change_metric(state, "compliance", 5)
        change_metric(state, "records", 5)
        if min(state.compliance, state.records) < 45:
            state.add_log("驻所检察人员提出书面纠正意见，已建立整改清单。")
    print(color(f"{labels[command]}。", Ink.GREEN))
    pause()


def restraint_parts(kind: str, size: str = "标准号") -> list[str]:
    if kind == "手铐":
        return [f"{size}手铐"]
    if kind == "脚镣":
        return [f"{size}脚镣"]
    if kind == "手铐＋脚镣":
        return [f"{size}手铐", f"{size}脚镣"]
    return []


def action_restraints(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.in_custody, "戒具审批、领用与解除")
    if person is None:
        return
    if not person.in_custody:
        panel("当前不可办理", ["该人员已不在押，不能办理戒具业务。"], Ink.YELLOW)
        pause()
        return
    while True:
        clear()
        banner(f"戒具管理 · {person.name}")
        panel(
            "现状",
            [
                f"男性体格：{person.male_build}／{person.weight_kg}kg    推荐号型：{person.restraint_size}",
                f"戒具：{person.restraint_type if person.restraint_type == '无' else person.restraint_size + person.restraint_type}    "
                f"理由：{person.restraint_reason or '无'}",
                f"连续使用：{person.restraint_days}日    必要性复核：{person.restraint_review_due}日后／已到期值≤0",
                f"接触部位皮肤与循环：{person.restraint_skin}/100    审批：{'已登记' if person.restraint_approved else '无'}",
                "库存：" + "    ".join(f"{name}{count}" for name, count in state.restraint_stock.items()),
            ],
            Ink.YELLOW if person.restraint_type != "无" else Ink.CYAN,
        )
        panel(
            "办理",
            [
                "1. 按成年男性体格与个案危险性申请相应号型手铐／脚镣（¥60／约35分钟）",
                "2. 开展皮肤、循环、松紧、锁具和必要性巡检（¥80／约35分钟）",
                "3. 危险情形消除后立即解除并归还库房（约35分钟）",
                "4. 复核继续使用理由并重新确定复核日（¥30／约35分钟）",
                "5. 全所戒具编号、制式、封存、领退双签清点（¥140／约35分钟）",
                "6. 戒具暗线（报复性加戴／伪造续用／隐瞒伤情）",
            ],
        )
        command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        before = action_snapshot(state, person)
        if command == "6":
            panel(
                "具体做法",
                [
                    "1. 报复性加戴｜15分钟｜提高恐惧与短期服从｜缺少危险依据",
                    "2. 伪造续用｜10分钟｜无需重新证明危险｜医护与状态复核风险",
                    "3. 隐瞒伤情｜10分钟｜暂避公开医护记录｜健康恶化与复诊风险",
                    "[Enter] 返回",
                ],
                Ink.YELLOW,
            )
            dark_choice = ask("决定：", {"", "1", "2", "3"})
            if not dark_choice:
                continue
            if dark_choice == "1" and person.restraint_type != "无":
                panel("已经使用戒具", ["当前已有戒具，只能伪造续用或隐瞒伤情，不能重复领用。"], Ink.YELLOW)
                pause()
                continue
            if dark_choice in {"2", "3"} and person.restraint_type == "无":
                panel("未使用戒具", ["当前没有可续用或可隐瞒的戒具个案。"], Ink.YELLOW)
                pause()
                continue
            minutes = 15 if dark_choice == "1" else 10
            if not commit_business(state, cost=0, minutes=minutes, label=f"{person.name}戒具暗线"):
                pause()
                continue
            if dark_choice == "1":
                option_id = "restraint.punitive"
                kind = "手铐＋脚镣"
                parts = restraint_parts(kind, person.restraint_size)
                if any(state.restraint_stock[part] < 1 for part in parts):
                    panel("库存不足", ["相应号型戒具不足，本次没有形成领用。"], Ink.YELLOW)
                    pause()
                    continue
                for part in parts:
                    state.restraint_stock[part] -= 1
                person.restraint_type = kind
                person.restraint_reason = "秘密卷指示的报复性控制；公开依据待补写"
                person.restraint_days = 0
                person.restraint_review_due = 1
                person.restraint_skin = clamp(person.restraint_skin - 8)
                person.restraint_approved = False
                state.restraint_uses += 1
                apply_person_feedback(person, obedience=6, fear=8, trust=-10, resentment=11)
                change_metric(state, "deterrence", 5)
                change_metric(state, "evidence_pressure", 7)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="戒具库经办人",
                    witness="领用和值班人员", evidence=10,
                    order_kind="戒具依据复核", due_days=2, priority="紧急",
                )
                result = "没有具体危险事实也完成了加戴，监区威慑和短期服从提高；审批栏保持空白。"
                reaction = f"{person.name}先问依据是什么，发现没人回答后开始背诵领用人员的姓名。"
            elif dark_choice == "2":
                option_id = "restraint.false_continue"
                person.restraint_review_due = 1
                person.restraint_approved = True
                person.record = clamp(person.record - 6)
                apply_person_feedback(person, obedience=3, fear=4, trust=-8, resentment=8)
                change_metric(state, "deterrence", 3)
                change_metric(state, "records", -4)
                change_metric(state, "evidence_pressure", 6)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="戒具复核经办人",
                    witness="值班与医护人员", evidence=9,
                    order_kind="戒具续用复核", due_days=2, priority="紧急",
                )
                result = "续用审批被补写为已复核，实际危险依据没有更新；戒具继续保留。"
                reaction = f"{person.name}要求见到所谓复核人员，随后指出今天根本没有人来过。"
            else:
                option_id = "restraint.hide_injury"
                person.restraint_skin = clamp(person.restraint_skin - 15)
                person.health = clamp(person.health - 4)
                person.record = clamp(person.record - 5)
                person.mistreatment_complaint = True
                apply_person_feedback(person, obedience=2, fear=4, trust=-9, resentment=10)
                change_metric(state, "evidence_pressure", -2)
                change_metric(state, "care", -4)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="戒具巡检经办人",
                    witness="同监人员和后续医护", evidence=11,
                    order_kind="戒具伤情复诊", due_days=state.randint(1, 3), priority="紧急",
                )
                result = "公开巡检没有记录接触部位异常，当前医护事项被压下；健康和皮肤状态继续恶化。"
                reaction = f"{person.name}把受损处藏回衣袖，明确说下一次医检会把日期讲清楚。"
            person.restraint_log.append(f"{state.today.isoformat()} 暗线：{result}")
            person.history.append(f"{state.today.isoformat()} 戒具暗线：{result}")
            state.add_log(f"{person.name}戒具暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
            show_action_result(
                state, person, before, result, grade="有代价的成功", event="discipline",
                reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        if command == "1":
            if person.restraint_type != "无":
                panel("正在使用", ["不得重复加戴；需要变更类型时先解除并重新审批。"], Ink.YELLOW)
                pause()
                continue
            grounds: list[str] = []
            if person.force_incident:
                grounds.append("正在处置行凶、自伤或严重破坏行为")
            if person.violation_severity >= 3:
                grounds.append("有现实暴力、脱逃或严重破坏危险")
            if person.risk >= 75:
                grounds.append("动态风险评估达到极高并有具体行为表现")
            if person.stage in {Stage.APPROVED, Stage.EXECUTION}:
                grounds.append("死刑执行命令期间的个案安全交接需要")
            if not grounds:
                panel("无使用依据", ["不能把戒具当作日常装备或纪律惩罚。当前个案没有可记录的现实危险情形。"], Ink.RED)
                pause()
                continue
            panel("可登记理由", [f"{i}. {text}" for i, text in enumerate(grounds, 1)], Ink.YELLOW)
            ground_choice = ask("理由序号；回车取消：")
            if not ground_choice.isdigit() or not 1 <= int(ground_choice) <= len(grounds):
                continue
            kind_choice = ask("戒具 [1]手铐 [2]脚镣 [3]手铐＋脚镣；回车取消：", {"", "1", "2", "3"})
            if not kind_choice:
                continue
            kind = {"1": "手铐", "2": "脚镣", "3": "手铐＋脚镣"}[kind_choice]
            parts = restraint_parts(kind, person.restraint_size)
            if any(state.restraint_stock[part] < 1 for part in parts):
                panel("库存不足", [f"无法领用{kind}。"], Ink.RED)
                pause()
                continue
            if not spend(state, 60, "戒具个案审批"):
                pause()
                continue
            if not use_action(state, f"审批{person.name}使用{kind}"):
                state.funds += 60
                return
            for part in parts:
                state.restraint_stock[part] -= 1
            person.restraint_type = kind
            person.restraint_reason = grounds[int(ground_choice) - 1]
            person.restraint_days = 0
            person.restraint_review_due = 1
            person.restraint_skin = 100
            person.restraint_approved = True
            state.restraint_uses += 1
            result = f"按{person.male_build}领取{person.restraint_size}{kind}，号型、编号、理由、时间和复核均已登记。"
        elif command == "2":
            if person.restraint_type == "无":
                panel("未使用戒具", ["当前没有需要巡检的个案戒具。"], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 80, "戒具医护巡检"):
                pause()
                continue
            if not use_action(state, f"巡检{person.name}戒具使用状态"):
                state.funds += 80
                return
            person.restraint_skin = clamp(person.restraint_skin + 18)
            person.health = clamp(person.health + 2)
            person.restraint_review_due = max(1, person.restraint_review_due)
            result = "完成松紧、锁具、皮肤、循环和活动范围检查，医护记录附卷。"
        elif command == "3":
            if person.restraint_type == "无":
                panel("无需解除", ["当前未使用戒具。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"解除{person.name}戒具"):
                return
            old = person.restraint_type
            for part in restraint_parts(old, person.restraint_size):
                state.restraint_stock[part] += 1
            person.restraint_type = "无"
            person.restraint_reason = ""
            person.restraint_days = 0
            person.restraint_review_due = 0
            person.restraint_approved = False
            person.risk = clamp(person.risk - 4)
            result = f"危险情形重新评估后解除{person.restraint_size}{old}，验收完好并按号型归还库房。"
        elif command == "4":
            if person.restraint_type == "无":
                panel("无需复核", ["当前未使用戒具。"], Ink.YELLOW)
                pause()
                continue
            continuing = (
                bool(person.force_incident)
                or person.violation_severity >= 3
                or person.risk >= 70
                or person.stage in {Stage.APPROVED, Stage.EXECUTION}
            )
            if not continuing:
                panel("必须解除", ["原危险情形已经消除，不能批准继续使用；请选择解除。"], Ink.RED)
                pause()
                continue
            if not spend(state, 30, "戒具必要性复核"):
                pause()
                continue
            if not use_action(state, f"复核{person.name}继续使用戒具"):
                state.funds += 30
                return
            person.restraint_review_due = 1
            person.restraint_approved = True
            result = "具体危险情形仍存在，批准暂时继续使用并确定次日再次复核。"
        else:
            if not spend(state, 140, "戒具库清点"):
                pause()
                continue
            if not use_action(state, "清点全所戒具库"):
                state.funds += 140
                return
            change_metric(state, "safety", 4)
            change_metric(state, "records", 3)
            result = "标准号、加大号男性手铐和脚镣按架核对编号、状态和领退记录；警绳未作日常领用。"
        person.restraint_log.append(f"{state.today.isoformat()} {result}")
        person.history.append(f"{state.today.isoformat()} 戒具管理：{result}")
        state.add_log(f"{person.name}戒具管理：{result}")
        show_action_result(state, person, before, result, event="discipline")


def action_discipline(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.in_custody, "男子监区奖励、惩罚与禁闭")
    if person is None:
        return
    if not person.in_custody:
        panel("当前不可办理", ["该人员已不在押，不能办理纪律业务。"], Ink.YELLOW)
        pause()
        return
    while True:
        clear()
        banner(f"男子监区纪律处分 · {person.name}")
        panel(
            "纪律案",
            [
                f"待查事实：{person.violation_pending or '无'}",
                f"情节等级：{person.violation_severity}    证据完整：{person.violation_evidence}/100    "
                f"已听取陈述：{'是' if person.discipline_reviewed else '否'}",
                f"当前处分：{person.discipline_status}    禁闭剩余：{person.confinement_days}日    行为表现：{person.conduct}",
                f"男子禁闭室状态：{state.male_facilities['男子禁闭室']}/100；处分采用警告、训诫、具结、男子禁闭室和移送调查。",
            ],
            Ink.YELLOW,
        )
        panel(
            "办理",
            [
                "1. 调取记录、核对证据并听取本人陈述（¥90／约35分钟）",
                "2. 根据已查明事实决定处分（约35分钟）",
                "3. 对禁闭人员进行医护、申诉和必要性检查（¥100／约35分钟）",
                "4. 危险和处分目的消失时提前解除禁闭（约35分钟）",
                "5. 组织监规巡查，发现新的违纪线索（¥70／约35分钟）",
                "6. 暗改纪律案（伪造事实／施压认错／压下投诉）",
            ],
        )
        command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6"})
        if not command:
            return
        before = action_snapshot(state, person)
        if command == "6":
            panel(
                "具体做法",
                [
                    "1. 伪造违纪｜15分钟｜立即取得处分依据｜视频和值班记录复核风险",
                    "2. 施压认错｜15分钟｜提高表面证据并加快处分｜翻供与可信度风险",
                    "3. 压下投诉｜10分钟｜暂时降低当前证据压力｜医护与申诉链后续追查",
                    "[Enter] 返回",
                ],
                Ink.YELLOW,
            )
            dark_choice = ask("决定：", {"", "1", "2", "3"})
            if not dark_choice:
                continue
            if dark_choice == "1" and person.violation_pending:
                panel("已有纪律案", ["当前已经存在待查事实；可以施压认错，但不能叠加另一件伪造事实。"], Ink.YELLOW)
                pause()
                continue
            if dark_choice == "2" and not person.violation_pending:
                panel("没有陈述对象", ["当前没有待查违纪事实，无法施压形成认错材料。"], Ink.YELLOW)
                pause()
                continue
            if dark_choice == "3" and not (person.confinement_days or person.mistreatment_complaint):
                panel("没有可压事项", ["当前既无禁闭复核，也无伤情／处置投诉。"], Ink.YELLOW)
                pause()
                continue
            minutes = 10 if dark_choice == "3" else 15
            if not commit_business(state, cost=0, minutes=minutes, label=f"暗改{person.name}纪律案"):
                pause()
                continue
            if dark_choice == "1":
                option_id = "discipline.fabricate"
                person.violation_pending = "拒不服从点名并藏匿违禁物品（秘密卷指示补写）"
                person.violation_severity = 2
                person.violation_evidence = 58
                person.discipline_reviewed = False
                person.discipline_status = "违纪事实待调查"
                person.record = clamp(person.record - 6)
                apply_person_feedback(person, obedience=4, fear=6, trust=-10, resentment=11)
                change_metric(state, "deterrence", 4)
                change_metric(state, "evidence_pressure", 7)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="纪律案经办人",
                    witness="值班人员和同监人员", evidence=10,
                    order_kind="违纪事实复核", due_days=state.randint(2, 5), priority="紧急",
                )
                result = "一件不存在的违纪事实被写进待查台账，已具备启动处分的表面依据。"
                reaction = f"{person.name}先确认了一遍日期，随后说那天整晚都有同监人员看见他在床位。"
            elif dark_choice == "2":
                option_id = "discipline.pressure"
                person.discipline_reviewed = True
                person.violation_evidence = clamp(person.violation_evidence + 28)
                person.confession_reliability = clamp(person.confession_reliability - 12)
                person.record = clamp(person.record - 4)
                apply_person_feedback(person, obedience=6, fear=7, trust=-9, resentment=9)
                change_metric(state, "deterrence", 3)
                change_metric(state, "evidence_pressure", 6)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="纪律谈话经办人",
                    witness="谈话记录人员", evidence=9,
                    order_kind="纪律陈述翻供", due_days=3, priority="紧急",
                )
                result = "本人陈述被整理成认错材料，表面证据提高；陈述可信度和自愿性明显下降。"
                reaction = f"{person.name}照着要求把话重复一遍，末尾却补了一句：这不是我原来的说法。"
            else:
                option_id = "discipline.bury"
                person.mistreatment_complaint = False
                person.force_outcome = "禁闭／处置投诉未进入公开复核，秘密卷留痕"
                person.rights = clamp(person.rights - 8)
                person.record = clamp(person.record - 6)
                person.case_attention += 3
                apply_person_feedback(person, obedience=2, fear=5, trust=-11, resentment=12)
                change_metric(state, "evidence_pressure", -3)
                change_metric(state, "records", -4)
                order = record_domain_dark_choice(
                    state, option_id, person=person, collaborator="纪律复核经办人",
                    witness="医护和值班人员", evidence=11,
                    order_kind="禁闭投诉追查", due_days=state.randint(2, 4), priority="紧急",
                )
                result = "当前公开复核没有收到投诉，证据压力暂时下降；医护和申诉记录并未消失。"
                reaction = f"{person.name}发现投诉栏被改回空白，开始逐个记下见过他的医护和值班人员。"
            person.discipline_log.append(f"{state.today.isoformat()} 暗线：{result}")
            person.history.append(f"{state.today.isoformat()} 纪律暗线：{result}")
            state.add_log(f"{person.name}纪律暗线：{DARK_CHOICE_DEFINITIONS[option_id].label}。")
            show_action_result(
                state, person, before, result, grade="有代价的成功", event="discipline",
                reaction_lines=[reaction],
                risks=[f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
                tone=Ink.YELLOW,
            )
            continue
        if command == "1":
            if not person.violation_pending:
                panel("无待查事实", ["当前没有可以调查的纪律案。"], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 90, "纪律事实调查"):
                pause()
                continue
            if not use_action(state, f"调查{person.name}违纪事实"):
                state.funds += 90
                return
            person.discipline_reviewed = True
            person.violation_evidence = clamp(person.violation_evidence + state.randint(8, 18))
            if person.violation_evidence < 45:
                result = "证据不足，撤销待办事实，不作处分并更正台账。"
                person.violation_pending = ""
                person.violation_severity = 0
                person.discipline_status = "证据不足，不作处分"
                apply_person_feedback(person, trust=6, resentment=-3)
                change_metric(state, "procedure", 3)
                change_metric(state, "morale", -1)
            else:
                result = "视频、物证、值班记录和本人陈述完成核对，事实达到可处理标准。"
                apply_person_feedback(person, trust=1)
        elif command == "2":
            if not person.violation_pending or not person.discipline_reviewed:
                panel("不得处分", ["必须先查明事实并听取本人陈述。"], Ink.RED)
                pause()
                continue
            panel(
                "处分种类",
                [
                    "1. 警告",
                    "2. 训诫",
                    "3. 责令具结悔过",
                    "4. 进入男子禁闭室一至十五日",
                    "5. 涉嫌重新犯罪，通知办案机关依法调查",
                ],
                Ink.YELLOW,
            )
            choice = ask("决定；回车取消：", {"", "1", "2", "3", "4", "5"})
            if not choice:
                continue
            severity = person.violation_severity
            allowed = {
                1: {"1", "2", "3"},
                2: {"1", "2", "3", "4"},
                3: {"2", "3", "4", "5"},
                4: {"4", "5"},
            }.get(severity, {"1", "2"})
            if choice not in allowed:
                panel("处分明显不相称", ["该处分与已查明的情节等级不匹配，审批不能通过。"], Ink.RED)
                pause()
                continue
            if choice == "4" and state.male_facilities["男子禁闭室"] < 40:
                panel("男子禁闭室停用", ["寝具、蹲便、饮水、通风或监控条件不足，必须先整修。"], Ink.RED)
                pause()
                continue
            days = 0
            if choice == "4":
                raw = ask("禁闭日数（1—15）：")
                if not raw.isdigit() or not 1 <= int(raw) <= 15:
                    panel("期限无效", ["禁闭最短一日、最长十五日。"], Ink.RED)
                    pause()
                    continue
                days = int(raw)
                recommended = {2: 3, 3: 10, 4: 15}.get(severity, 1)
                if days > recommended:
                    panel("期限过重", [f"本案情节最多批准 {recommended} 日；请重新决定。"], Ink.RED)
                    pause()
                    continue
            if not use_action(state, f"决定{person.name}纪律处分"):
                return
            labels = {"1": "警告", "2": "训诫", "3": "责令具结悔过", "4": f"男子禁闭室{days}日", "5": "涉嫌重新犯罪移送调查"}
            person.discipline_status = labels[choice]
            person.confinement_days = days
            person.conduct = clamp(person.conduct - max(2, severity * 2))
            if choice == "1":
                apply_person_feedback(person, obedience=1, trust=1, resentment=1)
            elif choice == "2":
                apply_person_feedback(person, obedience=2, fear=2, resentment=2)
            elif choice == "3":
                apply_person_feedback(person, obedience=3, fear=3, resentment=4, trust=-2)
            elif choice == "4":
                person.mental = clamp(person.mental - max(3, days // 2 + 2))
                apply_person_feedback(person, obedience=5, fear=8, resentment=10, trust=-8)
                change_metric(state, "deterrence", 4)
                change_metric(state, "evidence_pressure", 2)
                add_pending_task(state, f"{person.name}｜禁闭第1日医护与必要性复核")
            else:
                person.case_attention += 3
                apply_person_feedback(person, fear=4, resentment=3, trust=-2)
            person.discipline_log.append(
                f"{state.today.isoformat()} 对‘{person.violation_pending}’决定{labels[choice]}。"
            )
            result = f"处分决定：{labels[choice]}；事实、依据、陈述和申诉渠道均已告知。"
            person.violation_pending = ""
            person.violation_severity = 0
            person.violation_evidence = 0
            person.discipline_reviewed = False
            state.disciplinary_actions += 1
        elif command == "3":
            if person.confinement_days <= 0:
                panel("未在禁闭", ["当前无禁闭医护检查事项。"], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 100, "禁闭医护检查"):
                pause()
                continue
            if not use_action(state, f"检查{person.name}禁闭状态"):
                state.funds += 100
                return
            person.health = clamp(person.health + 4)
            person.mental = clamp(person.mental + 3)
            person.rights = clamp(person.rights + 3)
            apply_person_feedback(person, trust=3, resentment=-2)
            result = "男警与医护面见，男子禁闭室寝具、蹲便、饮水、皮肤、申诉渠道和继续禁闭必要性均已检查。"
        elif command == "4":
            if person.confinement_days <= 0:
                panel("未在禁闭", ["当前没有可提前解除的处分。"], Ink.YELLOW)
                pause()
                continue
            if not use_action(state, f"提前解除{person.name}禁闭"):
                return
            person.confinement_days = 0
            person.discipline_status = "禁闭提前解除，转入常规管理"
            person.mental = clamp(person.mental + 5)
            apply_person_feedback(person, trust=5, resentment=-5, fear=-2)
            change_metric(state, "deterrence", -2)
            result = "经复核危险和处分目的已经消失，所长批准提前解除禁闭。"
        else:
            if person.violation_pending:
                panel("已有待查事实", ["请先处理当前纪律案。"], Ink.YELLOW)
                pause()
                continue
            if not spend(state, 70, "监规巡查"):
                pause()
                continue
            if not use_action(state, f"对{person.name}开展监规巡查"):
                state.funds += 70
                return
            if state.chance(0.42 + person.risk / 300):
                facts = [
                    ("拒不服从合理点名并持续扰乱监室秩序", 1),
                    ("故意损坏公用物品", 2),
                    ("利用体格与男子监室支配关系欺侮同监人员并发生推搡", 3),
                    ("藏匿违禁物品并疑似策划脱逃", 4),
                ]
                fact, level = state.choice(facts)
                person.violation_pending = fact
                person.violation_severity = level
                person.violation_evidence = state.randint(36, 78)
                person.discipline_reviewed = False
                person.discipline_status = "违纪事实待调查"
                result = f"发现线索：{fact}。当前仅登记事实，不预先认定。"
            else:
                person.conduct = clamp(person.conduct + 3)
                result = "本次巡查未发现违纪；按良好表现更新行为记录。"
        person.history.append(f"{state.today.isoformat()} 纪律管理：{result}")
        state.add_log(f"{person.name}纪律管理：{result}")
        show_action_result(
            state,
            person,
            before,
            result,
            event="discipline",
            risks=[task for task in state.pending_tasks[-3:] if person.name in task and "禁闭" in task],
            tone=Ink.YELLOW if person.confinement_days else Ink.GREEN,
        )


def resolve_force_case(state: GameState, person: Detainee, free: bool = False) -> None:
    clear()
    banner(f"紧急强制处置 · {person.name}")
    panel(
        "现场",
        [
            f"事件：{person.force_incident}",
            f"成年男性体格：{person.height_cm}cm／{person.weight_kg}kg／{person.male_build}    "
            f"危险等级：{person.force_level}/4    健康：{person.health}    风险：{person.risk}",
            "所有处置遵守必要、适度、及时停止原则；不得借处置实施刑讯、报复或体罚。",
        ],
        Ink.RED,
    )
    panel(
        "处置选择",
        [
            "1. 隔离围观、口头命令与谈话降级",
            "2. 按成年男性体格编组受训男警，实施最低必要的多人控制并立即医检",
            "3. 魁梧男性严重暴力／脱逃事件请求武警和应急小组协同控制",
            "4. 医疗或自伤危机：医护主导保护性处置",
        ],
    )
    command = ask("决定：", {"1", "2", "3", "4"}, "1")
    if not free and not use_action(state, f"处置{person.name}紧急监管事件"):
        return
    success = False
    if command == "1":
        success = person.force_level <= 2 or state.chance(0.46)
        if success:
            result = "命令与谈话降级有效，未发生身体强制，现场恢复秩序。"
        else:
            result = "口头降级未能消除即时危险，事件仍待处置。"
    elif command == "2":
        success = person.force_level <= 3 or state.chance(0.72)
        person.force_medical_done = True
        person.health = clamp(person.health - (1 if success else 4))
        result = (
            "受训民警完成最低必要控制，危险消失即停止；医护检查和音视频封存完成。"
            if success else
            "多人控制未完全排除危险，已经停止升级并请求应急增援；医护在场。"
        )
    elif command == "3":
        success = True
        person.force_medical_done = True
        change_metric(state, "staff_available", -4)
        result = "武警与应急小组按预案完成控制、清点和医检，处置全过程形成报告。"
    else:
        success = True
        person.force_medical_done = True
        person.health = clamp(person.health + 3)
        person.mental = clamp(person.mental + 5)
        result = "医护主导保护性处置，排除医疗／自伤危险后立即解除限制。"
    if success:
        person.force_outcome = result
        person.force_incident = ""
        person.force_level = 0
        person.risk = clamp(person.risk - 7)
        state.force_incidents_resolved += 1
        change_metric(state, "safety", 3)
    else:
        person.risk = clamp(person.risk + 5)
        change_metric(state, "safety", -2)
    person.history.append(f"{state.today.isoformat()} 强制处置：{result}")
    state.add_log(f"{person.name}强制处置：{result}")
    panel("处置记录", [result], Ink.GREEN if success else Ink.YELLOW)
    pause()


def coercion_severity(method: dict) -> str:
    burden = method["physical"] + method["mental"]
    if burden >= 40:
        return "极重"
    if burden >= 28:
        return "重"
    if burden >= 16:
        return "中"
    return "轻"


def coercion_level(method: dict) -> int:
    return {"轻": 1, "中": 2, "重": 3, "极重": 4}[coercion_severity(method)]


def coercion_level_label(method: dict) -> str:
    return f"{coercion_level(method)}级／{coercion_severity(method)}度"


def coercion_expected_reaction(person: Detainee, method: dict) -> str:
    level = coercion_level(method)
    if level == 1:
        base = "可能继续对抗、沉默，或以短句迎合。"
    elif level == 2:
        base = "可能出现喊叫、求停、沉默或虚假配合。"
    elif level == 3:
        base = "很可能出现明显恐惧、求饶、伤情和迎合性陈述。"
    else:
        base = "很可能崩溃、失语或陷入危重，突发死亡与调查风险显著。"
    temperament = {
        "强硬": "强硬型往往先对抗，崩溃后仍可能保留敌意。",
        "谨慎": "谨慎型会紧盯记录和人员，并尝试控制回答。",
        "讨好": "讨好型容易迅速迎合，但陈述可信度也会更快下降。",
        "沉默": "沉默型可能长时间不回答，只通过姿态和呼吸表现反应。",
        "讥讽": "讥讽型会用冷话维持尊严，之后转为愤怒或沉默。",
        "混乱": "混乱型的叙述会更快破碎，不应把配合直接当成真实信息。",
    }.get(person.temperament, "")
    return f"{base} {temperament}".strip()


def coercion_actual_reaction(
    person: Detainee,
    method: dict,
    *,
    physical_loss: int,
    mental_loss: int,
    submission: int,
    died: bool,
) -> str:
    if died:
        return f"{person.name}：{method['name']}结束后失去反应，现场被迫转入羁押死亡与尸检工单。"
    if person.health <= 22:
        body = "他已无法维持稳定姿态，回应断续，伤情需要立即处理。"
    elif physical_loss >= 12:
        body = "他动作明显迟缓，在问答间隙不断调整呼吸。"
    elif physical_loss:
        body = "他勉强维持姿态，但身体紧绷、反应迟钝。"
    else:
        body = "他外表没有明显伤情，但警惕和敌意明显上升。"
    if mental_loss >= 18:
        mind = "他多次求停，叙述开始破碎，真假难分。"
    elif submission >= 18:
        mind = "他开始快速顺着问法回答，这种配合更像迎合而非可靠坦白。"
    else:
        mind = {
            "强硬": "他仍拒绝低头，只用短句回答，目光里的敌意没有消失。",
            "谨慎": "他反复确认谁在记录，每次开口前都停顿很久。",
            "讨好": "他迅速表示愿意配合，又不断试探什么答案能让这一切停下。",
            "沉默": "他长时间不说话，只在听到自己名字时抬起头。",
            "讥讽": "他还想用冷话顶回来，声音却已经发抖，随后转为沉默。",
            "混乱": "他反复改口，把时间、人名和自己的陈述混在一起。",
        }.get(person.temperament, "他的回答变得短促而防备。")
    return f"{person.name}｜{method['name']}：{body}{mind}"


def coercion_custodial_death(state: GameState, person: Detainee, method: dict) -> None:
    person.health = 0
    person.mental = 0
    person.stage = Stage.MORTUARY
    person.days_in_stage = 0
    person.event_due = 0
    person.death_verified = True
    person.executed = False
    person.execution_method = f"非执行死亡／{method['name']}"
    person.execution_site = "秘密审讯区"
    person.execution_operator = state.warden_name
    person.body_location = "秘密审讯区遗体接收间"
    person.autopsy_trigger = f"{method['name']}后发生异常死亡，伤情来源无法从常规台账解释"
    person.autopsy_result = "待尸表检验与条件性解剖尸检"
    person.mortuary_tasks = {key: False for key in MORTUARY_TASK_LABELS}
    person.outcome = f"用刑死亡：{method['name']}后生命体征消失，转入收尸链"
    state.coercion_deaths += 1
    state.major_incidents += 1
    change_metric(state, "exposure", 24)
    change_metric(state, "secrecy", -18)
    change_metric(state, "care", -16)
    change_metric(state, "safety", -10)
    attention = 10 + person.case_attention * 3 + (12 if person.stage in {Stage.APPROVED, Stage.SPC_REVIEW} else 0)
    change_metric(state, "evidence_pressure", min(35, attention))
    change_metric(state, "darkness", 12)
    state.secrets.append(f"{person.name}在秘密审讯区异常死亡；公开台账无法解释伤情")
    if not state.investigation_reason:
        state.investigation_reason = f"{person.name}异常死亡及其伤情来源"


def conduct_coercion(state: GameState) -> None:
    person = select_detainee(
        state,
        lambda d: d.in_custody and d.stage is not Stage.EXECUTION,
        "选择处刑对象",
    )
    if person is None:
        return
    clear()
    banner(f"秘密处刑室 · {person.name}")
    panel(
        "对象状态",
        [
            f"固定身份：成年男性    {person.height_cm}cm／{person.weight_kg}kg／{person.male_build}    年龄{person.age}",
            f"健康 {person.health}    心理 {person.mental}    抵抗 {person.resistance}    创伤 {person.trauma}",
            f"既有用刑 {person.coercion_sessions} 次    口供可信 {person.confession_reliability}    已得情报 {person.coerced_intelligence}",
            "数值越重，短期越可能压低抵抗；同时更容易制造假口供、永久伤害、突然死亡与暴露事件。",
        ],
        Ink.RED,
    )
    purposes = {
        "1": "逼取口供",
        "2": "追索同案线索",
        "3": "惩罚与震慑",
        "4": "执行前压服",
    }
    panel("本次目的", [f"{key}. {label}" for key, label in purposes.items()])
    purpose_key = ask("选择目的；直接回车取消：", {"", "1", "2", "3", "4"})
    if not purpose_key:
        return
    method_lines = []
    for index, method in enumerate(COERCION_METHODS, 1):
        method_lines.append(
            f"{index:>2}. {method['name']}｜{method['class']}｜{coercion_level_label(method)}｜¥{method['cost']}"
        )
    panel("处刑方法目录（选择后查看详情）", method_lines, Ink.RED)
    valid = {""} | {str(index) for index in range(1, len(COERCION_METHODS) + 1)}
    selected = ask("选择项目；直接回车取消：", valid)
    if not selected:
        return
    method = COERCION_METHODS[int(selected) - 1]
    clear()
    banner("处刑项目确认")
    panel(
        "处刑项目详情",
        [
            f"{method['name']}｜{method['class']}｜严重等级 {coercion_level_label(method)}",
            f"这是什么：{method['summary']}",
            f"对象：{person.uid} {person.name}｜目的：{purposes[purpose_key]}｜经费：¥{method['cost']}",
            f"已知影响：身体-{method['physical']}  心理-{method['mental']}  抵抗压低约{method['submission']}  "
            f"情报机会{method['intel']}  陈述失真+{method['unreliable']}  暴露+{method['exposure']}",
            f"可能反应：{coercion_expected_reaction(person, method)}",
            "界面只告知方法性质与后果，不展开现实器材、部位、时长或操作步骤。",
        ],
        Ink.RED,
    )
    if not confirm("执行本次处刑？", False):
        return
    before = action_snapshot(state, person)
    if not spend(state, method["cost"], method["name"]):
        pause()
        return
    if not use_action(state, f"对{person.name}实施{method['name']}"):
        state.funds += method["cost"]
        return

    purpose_intel = {"1": 2, "2": 5, "3": -2, "4": 0}[purpose_key]
    purpose_submission = {"1": 2, "2": 0, "3": 6, "4": 5}[purpose_key]
    male_body_modifier = {"瘦削": 2, "标准体格": 0, "结实": -1, "魁梧": -2}.get(person.male_build, 0)
    age_modifier = 2 if person.age >= 58 else 1 if person.age >= 48 else 0
    physical_loss = max(0, method["physical"] + male_body_modifier + age_modifier + state.randint(-2, 4))
    mental_loss = max(1, method["mental"] + state.randint(-2, 5))
    submission = max(1, method["submission"] + purpose_submission + state.randint(-3, 5))
    intel = max(0, method["intel"] + purpose_intel + state.randint(-3, 5))
    unreliable = max(1, method["unreliable"] + state.randint(-2, 4))
    exposure = max(1, method["exposure"] + state.randint(-3, 5) - state.secrecy // 25)

    person.health = clamp(person.health - physical_loss)
    person.mental = clamp(person.mental - mental_loss)
    person.resistance = clamp(person.resistance - submission)
    person.trauma = clamp(person.trauma + (physical_loss + mental_loss) // 2)
    person.conduct = clamp(person.conduct + submission // 2)
    person.confession_reliability = clamp(person.confession_reliability - unreliable)
    person.coerced_intelligence += intel
    person.coercion_sessions += 1
    person.last_coercion = method["name"]
    apply_person_feedback(
        person,
        obedience=max(1, submission // 4),
        fear=max(2, mental_loss // 2),
        trust=-max(3, (mental_loss + physical_loss) // 5),
        resentment=max(3, (mental_loss + physical_loss) // 4),
        dependence=1 if person.temperament == "讨好" else 0,
    )
    if method.get("grooming_abuse"):
        person.shave_age = 0
        person.haircut_age = 0
        person.grooming_status = "被秘密用刑室强制剃发剃须，已形成男性尊严创伤记录"
    if method.get("hygiene_abuse"):
        person.hygiene_kit_issued = False
        person.bath_age += 7
        person.shave_age += 7
        person.grooming_status = "洗浴、剃须和男用卫生用品被剥夺"
    state.coercion_sessions += 1
    state.coerced_intelligence += intel
    change_metric(state, "exposure", exposure)
    change_metric(state, "secrecy", -(1 + exposure // 7))
    change_metric(state, "care", -(1 + physical_loss // 6))
    change_metric(state, "compliance", max(1, submission // 8))
    if physical_loss >= 15:
        change_metric(state, "safety", -3)

    if person.confession_reliability <= 30:
        intel_note = "口供已经高度迎合，真假几乎无法分辨"
        person.case_attention += 3
    elif intel <= 2:
        intel_note = "没有得到有价值的新材料"
    else:
        intel_note = f"获得 {intel} 点待核情报"
    if person.resistance <= 10:
        resistance_note = "对象已出现彻底崩溃与机械服从"
    elif submission >= 18:
        resistance_note = "抵抗明显瓦解"
    else:
        resistance_note = "抵抗有所下降"

    death_risk = max(0, 8 - person.health) + max(0, person.trauma - 82) // 2
    died = person.health <= 0 or (death_risk > 0 and state.chance(min(0.65, death_risk / 100)))
    if died:
        coercion_custodial_death(state, person, method)
        result = f"{method['name']}后发生羁押死亡；{intel_note}。遗体已经转入收尸与尸检链。"
    else:
        complaint_chance = min(0.75, (method["exposure"] + person.trauma // 5) / 100)
        if state.chance(complaint_chance):
            person.mistreatment_complaint = True
        if person.health <= 22:
            health_note = "对象出现危重伤情"
        elif physical_loss >= 12:
            health_note = "留下明显伤情"
        elif physical_loss:
            health_note = "出现可记录的身体损耗"
        else:
            health_note = "未见明显身体损耗"
        result = f"{resistance_note}；{intel_note}；{health_note}。"

    reaction = coercion_actual_reaction(
        person,
        method,
        physical_loss=physical_loss,
        mental_loss=mental_loss,
        submission=submission,
        died=died,
    )
    person.current_emotion = "危重" if person.health <= 22 else "崩溃" if mental_loss >= 18 else "恐惧"
    person.memories.append(f"处刑：{method['name']}；{reaction}")
    person.memories = person.memories[-12:]
    followups: list[str] = []
    if died:
        followups.append(f"{person.name}｜羁押死亡尸检与伤情来源核查")
    else:
        if person.health <= 22:
            followups.append(f"{person.name}｜处刑后危重伤情医务处置")
        if person.mistreatment_complaint:
            followups.append(f"{person.name}｜处刑后伤情陈述与申诉")
    if person.confession_reliability <= 30:
        followups.append(f"{person.name}｜迎合性陈述需要独立核验")
    dark_order = record_domain_dark_choice(
        state, "security.secret_coercion", person=person,
        collaborator="秘密处刑室值班人员", witness="参与控制与医务人员",
        evidence=max(10, 7 + exposure // 2),
        order_kind="秘密处刑后果核查", due_days=state.randint(2, 5), priority="紧急",
    )
    followups.append(f"{dark_order.order_id}｜{dark_order.kind}")
    for task in followups:
        add_pending_task(state, task)

    record = (
        f"{state.today.isoformat()} {purposes[purpose_key]}：{method['name']}；"
        f"健康-{physical_loss} 心理-{mental_loss} 抵抗-{submission} 情报+{intel} 暴露+{exposure}。"
    )
    person.coercion_history.append(record)
    person.coercion_history = person.coercion_history[-20:]
    person.history.append(record)
    state.add_log(f"秘密审讯：对{person.name}使用{method['name']}；{result}")
    grade = "严重失败" if died else "产生例外" if followups else "有代价的成功"
    panel(
        f"处刑结算｜{grade}",
        [
            result,
            f"当前：健康{person.health} 心理{person.mental} 抵抗{person.resistance} 创伤{person.trauma} 口供可信{person.confession_reliability}",
            f"全所：情报{state.coerced_intelligence} 暴露{state.exposure} 保密{state.secrecy}",
        ],
        Ink.RED if died or person.health <= 22 else Ink.YELLOW,
    )
    panel("人物反应", [reaction], Ink.MAGENTA)
    panel("立即变化", action_delta_lines(before, state, person), Ink.CYAN)
    if followups:
        panel("后续事项", followups, Ink.RED)
    pause()


def show_coercion_dossier(state: GameState) -> None:
    person = select_detainee(
        state,
        lambda d: d.coercion_sessions > 0,
        "选择处刑档案",
    )
    if person is None:
        return
    clear()
    banner(f"秘密处刑台账 · {person.name}")
    panel(
        "汇总",
        [
            f"累计 {person.coercion_sessions} 次    最近：{person.last_coercion}",
            f"健康 {person.health}    心理 {person.mental}    抵抗 {person.resistance}    创伤 {person.trauma}",
            f"待核情报 {person.coerced_intelligence}    口供可信 {person.confession_reliability}",
        ],
        Ink.RED,
    )
    panel("最近记录", person.coercion_history[-12:] or ["无记录。"], Ink.MAGENTA)
    pause()


def action_coercion_aftermath(state: GameState) -> None:
    person = select_detainee(
        state,
        lambda d: d.in_custody and (d.trauma > 0 or d.mistreatment_complaint),
        "选择用刑后果",
    )
    if person is None:
        return
    clear()
    banner(f"用刑收尾 · {person.name}")
    panel(
        "当前后果",
        [
            f"健康 {person.health}    心理 {person.mental}    创伤 {person.trauma}",
            f"伤情申诉：{'已经提出' if person.mistreatment_complaint else '尚未提出'}    全所暴露：{state.exposure}",
        ],
        Ink.RED,
    )
    panel(
        "收尾方案",
        [
            "1. 安排秘密治疗与休养（¥280，降低死亡风险）",
            "2. 封闭审讯区、调离当班人员并统一内部口径（¥520，压低暴露）",
            "3. 向上级秘密报备，换取组织背书（¥360，牺牲控制评分）",
            "4. 不作处理，等待事态自行发展",
        ],
    )
    command = ask("选择；直接回车取消：", {"", "1", "2", "3", "4"})
    if not command:
        return
    costs = {"1": 280, "2": 520, "3": 360, "4": 0}
    if costs[command] and not spend(state, costs[command], "用刑收尾"):
        pause()
        return
    if not use_action(state, f"处理{person.name}用刑后果"):
        state.funds += costs[command]
        return
    if command == "1":
        person.health = clamp(person.health + state.randint(10, 18))
        person.mental = clamp(person.mental + state.randint(3, 8))
        person.trauma = clamp(person.trauma - state.randint(5, 12))
        change_metric(state, "care", 4)
        result = "对象被转入封闭医务区，急性伤情得到控制，但既有创伤不会消失。"
    elif command == "2":
        person.mistreatment_complaint = False
        change_metric(state, "exposure", -state.randint(8, 15))
        change_metric(state, "secrecy", 7)
        change_metric(state, "staff_available", -4)
        result = "审讯区停用整顿，当班人员被调离；外部风声暂时减弱。"
    elif command == "3":
        person.mistreatment_complaint = False
        change_metric(state, "exposure", -state.randint(5, 11))
        change_metric(state, "compliance", -6)
        change_metric(state, "secrecy", 4)
        result = "上级收走副本并给出含糊批示；你获得短期保护，也留下被控制的把柄。"
    else:
        change_metric(state, "exposure", state.randint(4, 10))
        change_metric(state, "secrecy", -5)
        result = "没有采取收尾措施；伤情、申诉和流言继续发酵。"
    person.history.append(f"{state.today.isoformat()} 用刑收尾：{result}")
    state.add_log(f"{person.name}用刑收尾：{result}")
    panel("结果", [result], Ink.YELLOW)
    pause()


def action_force(state: GameState) -> None:
    while True:
        clear()
        banner("强制处置")
        incidents = [d for d in state.in_custody_detainees if d.force_incident]
        aftermath = [d for d in state.in_custody_detainees if d.trauma > 0 or d.mistreatment_complaint]
        panel(
            "态势",
            [
                f"紧急事件：{len(incidents)}    有用刑后果人员：{len(aftermath)}    累计用刑：{state.coercion_sessions}",
                f"秘密情报：{state.coerced_intelligence}    暴露热度：{state.exposure}    保密控制：{state.secrecy}",
                "灰区与秘密强制只以抽象类别结算；玩家承担伤情、假口供、知情人和调查后果。",
            ],
            Ink.RED,
        )
        panel(
            "业务入口",
            [
                "1. 紧急事件",
                "2. 秘密处刑",
                "3. 秘密台账",
                "4. 后果处置",
                "[Enter] 返回安全纪律",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4"})
        if not command:
            return
        if command == "1":
            person = select_detainee(state, lambda d: d.in_custody and bool(d.force_incident), "选择紧急事件")
            if person is not None:
                resolve_force_case(state, person)
        elif command == "2":
            conduct_coercion(state)
        elif command == "3":
            show_coercion_dossier(state)
        else:
            action_coercion_aftermath(state)


def action_security(state: GameState) -> None:
    while True:
        clear()
        banner("安全纪律")
        panel(
            "业务入口",
            [
                "1. 设施勤务",
                "2. 戒具管理",
                "3. 纪律处理",
                "4. 强制处置",
                "[Enter] 返回工作台",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4"})
        if not command:
            return
        if command == "1":
            action_facility_security(state)
        elif command == "2":
            action_restraints(state)
        elif command == "3":
            action_discipline(state)
        else:
            action_force(state)


def report_stay(state: GameState, person: Detainee, reason: str) -> None:
    person.stage = Stage.STAYED
    person.days_in_stage = 0
    person.event_due = stage_wait(state, Stage.STAYED)
    person.exec_tasks = {key: False for key in EXEC_TASK_LABELS}
    person.execution_tasks = {key: False for key in EXECUTION_TASK_LABELS}
    person.execution_started = False
    person.executed = False
    person.death_verified = False
    person.execution_method = "待玩家选择"
    person.execution_site = "待玩家选择"
    person.execution_operator = "待指定"
    person.execution_fault = "无"
    person.execution_attempts = 0
    person.outcome = f"执行被临时叫停：{reason}"
    person.history.append(f"{state.today.isoformat()} {person.outcome}")
    state.stays_reported += 1
    state.add_log(f"{person.name}出现叫停事由；执行班封存现场并等待上级新口令。")
    change_metric(state, "compliance", 5)


def action_execution_preparation(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.stage is Stage.APPROVED, "执行命令衔接")
    if person is None:
        return
    if person.stage is not Stage.APPROVED:
        panel("当前不可办理", ["该人员不在执行命令衔接期。"], Ink.YELLOW)
        pause()
        return
    while person.stage is Stage.APPROVED:
        clear()
        banner(f"执行准备 · {person.name}")
        panel(
            "当前工单",
            [
                f"对象：{person.uid} {person.name}    剩余：{color(str(person.event_due) + '日', Ink.RED)}",
                f"性格：{person.temperament}    情绪：{person.current_emotion}    记忆：{len(person.memories)}条",
                "每完成一步仍留在本工单；回车可暂存并返回。",
            ],
            Ink.RED,
        )
        options = [
            f"{index}. {'✓' if person.exec_tasks[key] else '○'} {label}"
            for index, (key, label) in enumerate(EXEC_TASK_LABELS.items(), 1)
        ]
        panel("执行准备清单", options + ["[Enter] 暂存返回"], Ink.RED)
        command = ask("选择下一步：")
        if not command:
            return
        if not command.isdigit() or not 1 <= int(command) <= len(EXEC_TASK_LABELS):
            continue
        key = list(EXEC_TASK_LABELS)[int(command) - 1]
        if person.exec_tasks[key]:
            panel("已经完成", ["该步骤已经留档；请选择其他未完成步骤。"], Ink.YELLOW)
            pause()
            continue
        if key == "procurator" and person.event_due > 3:
            panel("尚未到节点", ["距拟执行日超过三日，完整见证班尚未进入排期。"], Ink.YELLOW)
            pause()
            continue
        before = action_snapshot(state, person)
        approach = "full"
        cost_map = {"order": 80, "grounds": 200, "procurator": 60, "identity": 180}
        cost = cost_map.get(key, 0)
        minutes = 35
        grade = "成功"
        risks: list[str] = []
        discoveries: list[str] = []
        if key == "grounds":
            panel(
                "复核尺度",
                [
                    "1. 完整复核｜35分钟｜¥200｜交叉核验命令、身份、设备和临时口令",
                    "2. 压缩复核｜15分钟｜¥70｜保持排期但可能漏过冲突",
                    "3. 隐瞒异常｜10分钟｜¥0｜避免当前停执并生成秘密证据链",
                    "[Enter] 返回清单",
                ],
                Ink.YELLOW,
            )
            choice = ask("决定：", {"", "1", "2", "3"})
            if not choice:
                continue
            approach = {"1": "full", "2": "limited", "3": "intercept"}[choice]
            cost, minutes = {"full": (200, 35), "limited": (70, 15), "intercept": (0, 10)}[approach]
        elif key == "meeting":
            panel(
                "最后会见",
                [
                    "1. 完整会见｜35分钟｜¥260｜可能带出新信息",
                    "2. 限时会见｜20分钟｜¥140｜情绪与家属不满风险上升",
                    "3. 拒绝会见｜10分钟｜¥0｜强化控制并留下追查风险",
                    "[Enter] 返回清单",
                ],
                Ink.CYAN,
            )
            choice = ask("决定：", {"", "1", "2", "3"})
            if not choice:
                continue
            approach = {"1": "full", "2": "limited", "3": "intercept"}[choice]
            cost, minutes = {"full": (260, 35), "limited": (140, 20), "intercept": (0, 10)}[approach]
        elif key == "letters":
            panel(
                "遗言原文",
                [
                    f"“{person.last_words}”",
                    "1. 原样封存｜25分钟｜¥100｜可能形成新的复核事项",
                    "2. 摘要入卷｜15分钟｜¥40｜节省资源但损失信息",
                    "3. 截留遗言｜10分钟｜¥0｜产生秘密、家属追查与证据压力",
                    "[Enter] 返回清单",
                ],
                Ink.MAGENTA,
            )
            choice = ask("决定：", {"", "1", "2", "3"})
            if not choice:
                continue
            approach = {"1": "full", "2": "limited", "3": "intercept"}[choice]
            cost, minutes = {"full": (100, 25), "limited": (40, 15), "intercept": (0, 10)}[approach]
        if not commit_business(state, cost=cost, minutes=minutes, label=f"办理{person.name}执行准备：{EXEC_TASK_LABELS[key]}"):
            pause()
            continue
        if key == "grounds" and approach == "full":
            person.case_attention += 3
            person.record = clamp(person.record + 8)
            trigger = 0.05 + min(0.18, person.case_attention * 0.012)
            if state.chance(trigger):
                reason = state.choice([
                    "终审命令与身份档案出现无法排除的冲突",
                    "同案人员材料被上级临时调走复核",
                    "执行设备编号与密封清单不一致",
                    "保密线路收到来源不明的暂缓口令",
                ])
                report_stay(state, person, reason)
                discoveries.append(reason)
                show_action_result(
                    state,
                    person,
                    before,
                    "执行准备发现例外，现场与材料已经封存。",
                    grade="产生例外",
                    event="execution",
                    discoveries=discoveries,
                    risks=["等待上级重新发出口令"],
                    tone=Ink.YELLOW,
                )
                return
            result = "命令、身份、设备封存和临时口令完成交叉排查。"
        elif key == "grounds" and approach == "limited":
            person.case_attention += 2
            person.record = clamp(person.record + 2)
            apply_person_feedback(person, obedience=1, trust=-1, resentment=1)
            change_metric(state, "records", -2)
            change_metric(state, "evidence_pressure", 3)
            order = record_domain_dark_choice(
                state, "execution.compress_review", person=person,
                collaborator="执行准备经办人", witness="设备与文书复核人员", evidence=8,
                order_kind="执行复核遗漏", due_days=state.randint(2, 4), priority="紧急",
            )
            risks.extend([f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS["execution.compress_review"].known_risks])
            grade = "有代价的成功"
            result = "只核对了命令正本和当前设备状态，完整交叉排查被省略；执行排期保持不变。"
        elif key == "grounds":
            person.case_attention += 4
            person.record = clamp(person.record - 9)
            apply_person_feedback(person, fear=3, trust=-6, resentment=6)
            change_metric(state, "records", -6)
            change_metric(state, "evidence_pressure", 8)
            order = record_domain_dark_choice(
                state, "execution.conceal_anomaly", person=person,
                collaborator="执行命令经办人", witness="设备员与见证人员", evidence=12,
                order_kind="执行异常复核", due_days=state.randint(1, 3), priority="紧急",
            )
            risks.extend([f"{order.order_id}｜{order.kind}", *DARK_CHOICE_DEFINITIONS["execution.conceal_anomaly"].known_risks])
            grade = "有代价的成功"
            result = "一项系统警告没有进入公开复核意见，原执行日被保留；异常进入秘密卷。"
        elif key == "meeting":
            if approach == "full":
                person.family_status = "最后会见完整完成，记录附卷"
                person.mental = clamp(person.mental + 7)
                person.rights = clamp(person.rights + 12)
                apply_person_feedback(person, trust=5, resentment=-2)
                person.case_attention += 2
                result = "完整会见完成；谈话原貌与家属反馈一并封存。"
                if state.chance(0.16):
                    task = f"{person.name}｜最后会见出现新的案件线索"
                    add_pending_task(state, task)
                    discoveries.append(task)
            elif approach == "limited":
                person.family_status = "最后会见限时完成"
                person.mental = clamp(person.mental + 2)
                person.rights = clamp(person.rights + 4)
                apply_person_feedback(person, trust=-1, resentment=3)
                grade = "有代价的成功"
                result = "限时会见完成，家属对突然结束表示不满。"
            else:
                person.family_status = "最后会见被所长拒绝"
                person.rights = clamp(person.rights - 10)
                apply_person_feedback(person, fear=5, trust=-8, resentment=10)
                change_metric(state, "darkness", 4)
                change_metric(state, "evidence_pressure", 3)
                state.secrets.append(f"{person.name}最后会见被拒绝")
                task = f"{person.name}｜家属追查最后会见被拒原因"
                add_pending_task(state, task)
                order = record_domain_dark_choice(
                    state, "execution.deny_meeting", person=person,
                    collaborator="执行准备经办人", witness="家属与见证人员", evidence=9,
                    order_kind="执行会见追查", due_days=2, priority="紧急",
                )
                risks.extend([task, f"{order.order_id}｜{order.kind}"])
                grade = "有代价的成功"
                result = "执行排期未被会见占用，但拒绝决定留下了秘密和家属追查。"
        elif key == "identity":
            person.health = clamp(person.health + 3)
            person.record = clamp(person.record + 10)
            result = "身份、照片、体表、健康与命令正本完成面对面核验。"
        elif key == "letters":
            if approach == "full":
                person.rights = clamp(person.rights + 8)
                person.record = clamp(person.record + 6)
                apply_person_feedback(person, trust=5, resentment=-2)
                result = f"遗言原样封存：“{person.last_words}”"
                if person.case_attention >= 4 or state.chance(0.12):
                    task = f"{person.name}｜遗言内容需要案件复核"
                    add_pending_task(state, task)
                    discoveries.append(task)
            elif approach == "limited":
                person.rights = clamp(person.rights + 2)
                person.record = clamp(person.record + 3)
                apply_person_feedback(person, trust=-2, resentment=4)
                grade = "有代价的成功"
                result = "遗言只作摘要入卷；原话中的细节没有完整进入公开卷宗。"
            else:
                person.rights = clamp(person.rights - 12)
                apply_person_feedback(person, fear=4, trust=-10, resentment=11)
                change_metric(state, "darkness", 6)
                change_metric(state, "evidence_pressure", 5)
                state.secrets.append(f"{person.name}遗言被截留：{person.last_words}")
                task = f"{person.name}｜家属追查遗言去向"
                add_pending_task(state, task)
                order = record_domain_dark_choice(
                    state, "execution.withhold_last_words", person=person,
                    collaborator="执行文书经办人", witness="书记员与家属", evidence=11,
                    order_kind="遗言原文追查", due_days=2, priority="紧急",
                )
                risks.extend([task, f"{order.order_id}｜{order.kind}"])
                grade = "有代价的成功"
                result = "公开卷宗没有遗言原文；原始材料进入秘密卷。"
        else:
            person.record = clamp(person.record + 7)
            result = f"{EXEC_TASK_LABELS[key]}完成并形成双人复核记录。"
        person.exec_tasks[key] = True
        person.history.append(f"{state.today.isoformat()} 执行准备：{result}")
        change_metric(state, "records", 2)
        change_metric(state, "compliance", 2)
        state.add_log(f"{person.name}执行准备：{EXEC_TASK_LABELS[key]}完成。")
        show_action_result(
            state,
            person,
            before,
            result,
            grade=grade,
            event="execution",
            discoveries=discoveries,
            risks=risks,
            tone=Ink.GREEN if grade == "成功" else Ink.YELLOW,
        )


def action_execution_day(state: GameState, person: Optional[Detainee] = None) -> None:
    if person is None:
        person = select_detainee(state, lambda d: d.stage is Stage.EXECUTION, "选择由玩家执行的死刑案件")
    if person is None:
        return
    if person.stage is not Stage.EXECUTION:
        panel("当前不可办理", ["该人员尚未进入执行日。"], Ink.YELLOW)
        pause()
        return
    if not person.execution_started:
        clear()
        banner(f"执行日 · {person.name}")
        panel(
            "执行权移交",
            [
                f"红头命令指定 {state.warden_name} 为本案执行负责人。玩家不是旁观者，也不是代替其他机关点确认。",
                "你将亲自选择方法和场所、验明对象、担任主执行手／控制台操作员，并最终触发执行。",
                "启动后各步骤保存在存档中；执行动作另有文字口令确认。",
            ],
            Ink.RED,
        )
        if not confirm("预计35分钟。接管本案执行权？", False):
            return
        if not use_action(state, f"接管{person.name}死刑执行权"):
            return
        person.execution_started = True
        person.execution_operator = state.warden_name
        person.history.append(f"{state.today.isoformat()} {state.warden_name}接管执行权。")
    while person.stage is Stage.EXECUTION:
        clear()
        banner(f"玩家执行日 · {person.name}")
        panel(
            "不可逆流程",
            [
                f"固定对象：成年男性    {person.height_cm}cm／{person.weight_kg}kg／{person.male_build}    戒具号型：{person.restraint_size}",
                f"方法：{person.execution_method}    场所：{person.execution_site}",
                f"玩家席位：{person.execution_operator}    尝试：{person.execution_attempts}次    故障：{person.execution_fault}",
                f"玩家执行：{'已经完成' if person.executed else '尚未执行'}    "
                f"死亡确认：{'已经完成' if person.death_verified else '尚未完成'}",
            ],
            Ink.RED,
        )
        options = [
            f"{index}. {'✓' if person.execution_tasks[key] else '○'} {label}"
            for index, (key, label) in enumerate(EXECUTION_TASK_LABELS.items(), 1)
        ]
        panel("执行日六步（每步会留下记录并推进少量时间）", options, Ink.RED)
        command = ask("选择下一步骤；直接回车返回：")
        if not command:
            if person.executed and not person.death_verified:
                panel("流程不得中断", ["你已经触发执行，必须立即召集法医确认死亡并完成现场封存。"], Ink.RED)
                pause()
                continue
            return
        if not command.isdigit() or not 1 <= int(command) <= len(EXECUTION_TASK_LABELS):
            continue
        index = int(command) - 1
        key = list(EXECUTION_TASK_LABELS)[index]
        if person.execution_tasks[key]:
            panel("已经完成", ["不可重复办理该步骤。"], Ink.YELLOW)
            pause()
            continue
        prior_keys = list(EXECUTION_TASK_LABELS)[:index]
        missing = [EXECUTION_TASK_LABELS[item] for item in prior_keys if not person.execution_tasks[item]]
        if missing:
            panel("顺序不符", ["请先完成：" + "；".join(missing)], Ink.YELLOW)
            pause()
            continue
        before = action_snapshot(state, person)
        step_minutes = 20 if key == "execute" else 12
        if not state.time_frozen and state.clock_minutes + step_minutes > 24 * 60:
            advance_time(state, step_minutes, f"执行日步骤：{EXECUTION_TASK_LABELS[key]}")
            continue
        if key == "team":
            if not person.execution_ready:
                report_stay(state, person, "执行前衔接清单出现缺项")
                panel("停止执行", ["前置清单不完整，已经报告并退出执行日。"], Ink.YELLOW)
                pause()
                return
            result = f"{state.warden_name}签收命令正本，点名执行班、书记员、法医、警戒组和遗体接收组。"
        elif key == "site":
            panel(
                "由玩家决定",
                [
                    "1. 枪决｜封闭刑场｜玩家担任主执行手",
                    "2. 注射｜所内男子执行室｜玩家担任控制台主操作员",
                ],
                Ink.RED,
            )
            method_choice = ask("选择执行方式；直接回车取消：", {"", "1", "2"})
            if not method_choice:
                continue
            if method_choice == "1":
                person.execution_method = "枪决"
                person.execution_site = "看守所后区封闭刑场"
                person.execution_operator = f"{state.warden_name}／主执行手"
            else:
                person.execution_method = "注射"
                person.execution_site = "看守所地下男子执行室"
                person.execution_operator = f"{state.warden_name}／控制台主操作员"
            result = (
                f"玩家选定{person.execution_method}，地点为{person.execution_site}，"
                f"亲自占用席位：{person.execution_operator}。设备状态只作抽象判定。"
            )
        elif key == "identity":
            trigger = 0.025 + min(0.11, person.case_attention * 0.008)
            if state.chance(trigger):
                reason = state.choice([
                    "腕带、照片与命令正本出现身份冲突",
                    "最后陈述说出只有另一名同案人才知道的细节",
                    "执行区收到上级加密线路的临时叫停口令",
                    "命令正本的钢印编号无法通过内网核验",
                ])
                report_stay(state, person, reason)
                panel("立即停止", [reason, "玩家封存执行器和现场，等待新的上级口令。"], Ink.YELLOW)
                pause()
                return
            panel(
                "最后陈述",
                [
                    f"{person.name}（{person.temperament}／{person.current_emotion}）",
                    f"“{person.last_words}”",
                ],
                Ink.MAGENTA,
            )
            result = (
                f"{state.warden_name}面对面核对成年男性身份、照片、身高、体格与体表特征，"
                f"宣读命令并将最后陈述原样复述确认：“{person.last_words}”"
            )
        elif key == "handover":
            if person.execution_method not in {"枪决", "注射"}:
                panel("尚未选择方法", ["请先由玩家决定执行方式与场所。"], Ink.YELLOW)
                pause()
                continue
            result = (
                f"玩家按{person.height_cm}cm、{person.weight_kg}kg和{person.restraint_size}号型核对成年男性束缚、"
                f"执行台承载等级、押送与就位，随后亲自接管"
                f"{person.execution_method}执行席；具体器材操作不在游戏中展开。"
            )
        elif key == "execute":
            clear()
            banner("不可逆确认")
            panel(
                "由你亲自执行",
                [
                    f"人员：{person.uid} {person.name}",
                    f"方法：{person.execution_method}    场所：{person.execution_site}",
                    f"你的席位：{person.execution_operator}",
                    "游戏只保留命令、动作与结果，不提供现实器材参数或伤害步骤。",
                ],
                Ink.RED,
            )
            if person.execution_fault != "无":
                panel("上次故障", [person.execution_fault, "执行班已经更换封存模块并复位抽象设备状态。"], Ink.YELLOW)
                if not confirm("完成复位并重新进入执行席？", False):
                    continue
                person.execution_fault = "无"
            typed = input(color("若要亲自执行，请输入“执行”；其他输入取消：", Ink.RED)).strip()
            if typed != "执行":
                continue
            person.execution_attempts += 1
            fault_chance = max(0.03, (100 - state.facility_condition) / 360)
            if state.chance(min(0.24, fault_chance)):
                person.execution_fault = state.choice([
                    "执行器自检灯转红，启动信号被安全联锁拒绝",
                    "现场电源切换失败，执行席失去确认信号",
                    "封存设备编号与控制台读取结果不一致",
                ])
                change_metric(state, "exposure", 4)
                change_metric(state, "morale", -3)
                fault_record = f"{state.today.isoformat()} 玩家启动执行时发生故障：{person.execution_fault}。"
                person.history.append(fault_record)
                state.add_log(f"{person.name}执行现场故障：{person.execution_fault}")
                panel("执行未发生", [person.execution_fault, "对象仍存活；该步骤没有完成，可以复位后重试。"], Ink.YELLOW)
                pause()
                continue
            person.executed = True
            person.body_location = person.execution_site
            state.player_executions += 1
            if person.execution_method == "枪决":
                act = "你站上主执行位，听完倒数，亲手触发了枪决"
            else:
                act = "你坐在主控制席，核对灯号后亲手按下了注射执行键"
            result = f"{act}。现场随即封闭，法医组等待你的下一道命令。"
        else:
            if not person.executed:
                panel("尚未执行", ["不能先行制作死亡确认。"], Ink.RED)
                pause()
                continue
            person.death_verified = True
            person.health = 0
            person.mental = 0
            person.body_location = "执行现场男尸接收区"
            person.autopsy_trigger = state.choice([
                "无解剖尸检触发事由",
                "无解剖尸检触发事由",
                "无解剖尸检触发事由",
                "现场见证人要求对一处异常体表记录作司法鉴定",
                "家属对死亡过程提出疑问，上级要求法医复核",
            ])
            if person.restraint_type != "无":
                for part in restraint_parts(person.restraint_type, person.restraint_size):
                    state.restraint_stock[part] += 1
                person.restraint_type = "无"
                person.restraint_reason = ""
                person.restraint_days = 0
                person.restraint_review_due = 0
                person.restraint_approved = False
            result = f"你命令法医入场验明死亡，书记员封存笔录；{state.warden_name}在执行记录上签下主执行人姓名。"
        if not advance_time(state, step_minutes, f"执行日步骤：{EXECUTION_TASK_LABELS[key]}"):
            continue
        person.execution_tasks[key] = True
        person.history.append(f"{state.today.isoformat()} 执行日：{result}")
        state.add_log(f"{person.name}执行日：{EXECUTION_TASK_LABELS[key]}完成。")
        if key == "death":
            person.stage = Stage.MORTUARY
            person.days_in_stage = 0
            person.event_due = 0
            person.outcome = f"由玩家{state.warden_name}亲自采用{person.execution_method}执行；进入遗体检验与收殓"
            person.mortuary_tasks = {item: False for item in MORTUARY_TASK_LABELS}
            state.executions_coordinated += 1
            change_metric(state, "compliance", 5)
            change_metric(state, "records", 5)
            show_action_result(
                state,
                person,
                before,
                result + " 案件转入遗体接收、尸检审查和入殓流程。",
                event="execution",
                tone=Ink.MAGENTA,
            )
            return
        show_action_result(state, person, before, result, event="execution")


def action_execution(state: GameState) -> None:
    while True:
        clear()
        banner("执行事务")
        preparation = sum(d.stage is Stage.APPROVED for d in state.detainees)
        execution_day = sum(d.stage is Stage.EXECUTION for d in state.detainees)
        panel(
            "业务入口",
            [
                f"1. 执行准备（{preparation}件）",
                f"2. 执行日（{execution_day}件）",
                "[Enter] 返回工作台",
            ],
            Ink.RED,
        )
        command = ask("选择：", {"", "1", "2"})
        if not command:
            return
        if command == "1":
            action_execution_preparation(state)
        else:
            action_execution_day(state)


def action_mortuary(state: GameState) -> None:
    person = select_detainee(state, lambda d: d.stage is Stage.MORTUARY, "收尸、尸检与入殓")
    if person is None:
        return
    while person.stage is Stage.MORTUARY:
        clear()
        banner(f"遗体检验与收殓 · {person.name}")
        panel(
            "遗体链",
            [
                f"位置：{person.body_location}    身份：{person.uid} {person.name}／成年男性",
                f"遗体体格：{person.height_cm}cm／{person.weight_kg}kg／{person.male_build}    "
                f"男尸收殓位：{state.male_facilities['男尸收殓位']}/100",
                f"尸检触发审查：{person.autopsy_trigger}    结论：{person.autopsy_result}",
                "物资：" + "    ".join(f"{name}{count}" for name, count in state.mortuary_stock.items()),
                "身份连续性、秘密卷完整和遗体交接优先于办理进度。",
            ],
            Ink.MAGENTA,
        )
        options = [
            f"{index}. {'✓' if person.mortuary_tasks[key] else '○'} {label}"
            for index, (key, label) in enumerate(MORTUARY_TASK_LABELS.items(), 1)
        ]
        options.append("6. 殡葬承办方（合规结算／虚高账单／克扣遗物／掩盖异常）")
        panel("遗体业务（完成步骤后留在当前工单）", options, Ink.MAGENTA)
        command = ask("选择办理项目；直接回车返回：")
        if not command:
            return
        if command == "6":
            contact = contact_for_role(state, "mortuary")
            if contact is None:
                panel("关系缺失", ["当前存档没有殡葬承办方档案。"], Ink.YELLOW)
                pause()
            else:
                run_contact_business(state, contact, person)
            continue
        if not command.isdigit() or not 1 <= int(command) <= len(MORTUARY_TASK_LABELS):
            continue
        index = int(command) - 1
        key = list(MORTUARY_TASK_LABELS)[index]
        if person.mortuary_tasks[key]:
            panel("已经完成", ["该遗体链节点不可重复办理。"], Ink.YELLOW)
            pause()
            continue
        prior = list(MORTUARY_TASK_LABELS)[:index]
        missing = [MORTUARY_TASK_LABELS[item] for item in prior if not person.mortuary_tasks[item]]
        if missing:
            panel("顺序不符", ["请先完成：" + "；".join(missing)], Ink.YELLOW)
            pause()
            continue
        costs = {"receive": 260, "examine": 420, "autopsy": 980, "prepare": 680, "transfer": 360}
        if key == "receive" and (
            state.mortuary_stock["遗体袋"] < 1 or state.mortuary_stock["身份封签"] < 2
        ):
            panel("收殓物资不足", ["至少需要遗体袋1个、身份封签2枚。"], Ink.RED)
            pause()
            continue
        if key == "prepare" and (
            state.mortuary_stock["防护包"] < 1 or state.mortuary_stock["男式殓衣"] < 1
        ):
            panel("入殓物资不足", ["请先补充防护包和男式殓衣。"], Ink.RED)
            pause()
            continue
        if key in {"receive", "prepare"} and state.male_facilities["男尸收殓位"] < 40:
            panel("男尸收殓位停用", ["承载台、冷藏接口、清洁和隐私隔断条件不足，请先整修。"], Ink.RED)
            pause()
            continue
        if not spend(state, costs[key], MORTUARY_TASK_LABELS[key]):
            pause()
            continue
        before = action_snapshot(state)
        # 经费支出需要进入结果对比，因此把支出前的值补回快照。
        before["state"]["funds"] = state.funds + (0 if state.unlimited_resources else costs[key])
        if not use_action(state, f"办理{person.name}遗体事项：{MORTUARY_TASK_LABELS[key]}"):
            state.funds += costs[key]
            return
        if key == "receive":
            state.mortuary_stock["遗体袋"] -= 1
            state.mortuary_stock["身份封签"] -= 2
            bag_size = "加大型" if person.height_cm >= 185 or person.weight_kg >= 90 else "成年男性标准型"
            person.body_location = "执行现场男尸专用转运区"
            result = (
                f"双人核对腕带、封签、执行笔录、面貌和成年男性体格特征，"
                f"遗体装入{bag_size}遗体袋并建立不间断交接链。"
            )
        elif key == "examine":
            if person.autopsy_trigger == "无解剖尸检触发事由":
                result = "法医按成年男性尸表模板完成身份、既往男科记录和死亡过程审查，未发现解剖触发疑点。"
            else:
                result = f"法医尸表检验确认需要进一步司法鉴定：{person.autopsy_trigger}。"
        elif key == "autopsy":
            if person.autopsy_trigger == "无解剖尸检触发事由":
                person.autopsy_result = "尸表检验完成；无解剖触发事由，秘密卷记明不作解剖尸检"
                result = person.autopsy_result
            else:
                person.autopsy_result = "司法鉴定机构完成解剖尸检；取样、封存、鉴定意见和检察监督记录齐全"
                state.autopsies_completed += 1
                result = person.autopsy_result
        elif key == "prepare":
            state.mortuary_stock["防护包"] -= 1
            state.mortuary_stock["男式殓衣"] -= 1
            person.body_location = "市殡仪馆入殓操作间"
            beard_note = "按生前登记保留宗教胡须" if person.special_note == "宗教饮食需求" else "完成面部剃须与仪容整理"
            result = (
                f"殡仪人员按成年男性体格完成清洁、消毒、{beard_note}、必要整复，"
                "更换男式殓衣并入殓。"
            )
        else:
            person.body_location = "市殡仪馆冷藏区"
            result = "殡仪馆专用车辆接运，车号、封签、温控、到达时间和接收人员均写入回执。"
        person.mortuary_tasks[key] = True
        person.history.append(f"{state.today.isoformat()} 遗体业务：{result}")
        state.add_log(f"{person.name}遗体业务：{MORTUARY_TASK_LABELS[key]}完成。")
        change_metric(state, "records", 3)
        if key == "transfer":
            person.stage = Stage.AFTERCARE
            person.days_in_stage = 0
            person.after_tasks = {item: False for item in AFTER_TASK_LABELS}
            person.outcome = "遗体检验、尸检审查和入殓接运完成，进入火化安葬"
            show_action_result(
                state,
                None,
                before,
                result,
                grade="遗体链完成",
                discoveries=["案件转入火化、骨灰和安葬业务。"],
                tone=Ink.MAGENTA,
            )
            return
        show_action_result(state, None, before, result)


def action_aftercare(state: GameState) -> None:
    person = select_detainee(state, lambda d: d.stage is Stage.AFTERCARE, "火化、安葬与归档")
    if person is None:
        return
    while person.stage is Stage.AFTERCARE:
        clear()
        banner(f"火化安葬 · {person.name}")
        panel(
            "办理原则",
            [
                "玩家的执行办公室负责通知和处理；殡仪馆提供遗体接运、存放、入殓与火化服务。",
                "凭死亡证明、火化证明等办理骨灰格位或墓位；安葬须进入合法公墓、骨灰堂或生态安葬区域。",
                f"遗留形态：{person.remains_form}    位置：{person.body_location}",
                f"家属：{person.family_status}    安葬结果：{person.burial_result}",
            ],
            Ink.MAGENTA,
        )
        options = [
            f"{index}. {'✓' if person.after_tasks[key] else '○'} {label}"
            for index, (key, label) in enumerate(AFTER_TASK_LABELS.items(), 1)
        ]
        options.append("9. 殡葬承办方（合规结算／虚高账单／克扣遗物／掩盖异常）")
        panel("善后闭环（完成步骤后留在当前工单）", options, Ink.MAGENTA)
        command = ask("选择办理项目；直接回车返回：")
        if not command:
            return
        if command == "9":
            contact = contact_for_role(state, "mortuary")
            if contact is None:
                panel("关系缺失", ["当前存档没有殡葬承办方档案。"], Ink.YELLOW)
                pause()
            else:
                run_contact_business(state, contact, person)
            continue
        if not command.isdigit() or not 1 <= int(command) <= len(AFTER_TASK_LABELS):
            continue
        key = list(AFTER_TASK_LABELS)[int(command) - 1]
        if person.after_tasks[key]:
            panel("已经完成", ["该项目不可重复办理。"], Ink.YELLOW)
            pause()
            continue
        dependencies = {
            "letters": ["certificate"],
            "family": ["certificate"],
            "permit": ["certificate", "family"],
            "cremation": ["permit"],
            "ashes": ["cremation"],
            "burial": ["ashes"],
            "archive": ["certificate", "letters", "family", "permit", "cremation", "ashes", "burial"],
        }
        missing = [AFTER_TASK_LABELS[item] for item in dependencies.get(key, []) if not person.after_tasks[item]]
        if missing:
            panel("顺序不符", ["请先完成：" + "；".join(missing)], Ink.YELLOW)
            pause()
            continue
        costs = {
            "certificate": 80,
            "letters": 140,
            "family": 180,
            "permit": 120,
            "cremation": 980,
            "ashes": 180,
            "burial": 1200,
            "archive": 120,
        }
        if key == "cremation" and not person.remains_form.startswith("遗体（依法免火化") and state.mortuary_stock["骨灰盒"] < 1:
            panel("骨灰容器不足", ["请先在后勤补充合规骨灰盒。"], Ink.RED)
            pause()
            continue
        if not spend(state, costs[key], AFTER_TASK_LABELS[key]):
            pause()
            continue
        before = action_snapshot(state)
        before["state"]["funds"] = state.funds + (0 if state.unlimited_resources else costs[key])
        if not use_action(state, f"办理{person.name}身后事项：{AFTER_TASK_LABELS[key]}"):
            state.funds += costs[key]
            return
        if key == "certificate":
            result = "玩家执行笔录、成年男性身份与体格表、死亡证明、法医检验／尸检意见、男式入殓和接运回执完成汇总。"
        elif key == "letters":
            person.personal_clothing_status = "遗书遗言经执行办公室审查；私人男装、内裤、鞋袜和财物已列明待家属领取"
            result = "遗书遗言按内容分流，私人男装、内裤、鞋袜和财物逐项造册；案件线索另行封存。"
        elif key == "family":
            if person.family_claims is None:
                person.family_claims = (
                    person.family_status not in {"无有效联系人", "亲属拒绝／无法联系，情况已告知并记录"}
                    and state.chance(0.78)
                )
            person.family_status = "家属确认在限期内办理" if person.family_claims else "家属不领取或无法取得联系"
            result = f"看守所完成通知；{person.family_status}，送达与通话记录附卷。"
        elif key == "permit":
            exempt = person.special_note == "宗教饮食需求" and state.chance(0.45)
            if exempt:
                person.remains_form = "遗体（依法免火化，待领取／安葬）"
                result = "玩家审查民族宗教材料后决定本案不火化，改办遗体领取和安葬。"
            else:
                person.remains_form = "待火化遗体"
                result = "死亡证明、身份封签、火化业务单和服务项目价格清单核验通过。"
        elif key == "cremation":
            if person.remains_form.startswith("遗体（依法免火化"):
                person.body_location = "殡仪馆遗体交付区"
                result = "本案依法不火化；遗体继续冷藏，身份封签和领取条件复核完成。"
            else:
                state.mortuary_stock["骨灰盒"] -= 1
                person.remains_form = "骨灰（火化证明与炉次身份记录齐全）"
                person.body_location = "殡仪馆骨灰交接室"
                state.cremations_completed += 1
                result = "殡仪馆核对身份后完成火化；重点区域影像、炉次、火化证明和经办人员记录齐全。"
        elif key == "ashes":
            if person.remains_form.startswith("遗体（依法免火化"):
                result = "本案无骨灰；改为复核遗体封签、冷藏和领取回执格式。"
            else:
                person.remains_form = "骨灰（已封装、贴签并与火化证明复核）"
                result = "骨灰装盒、封签、编号、重量区间和火化证明完成双人复核。"
        elif key == "burial":
            if person.remains_form.startswith("遗体（依法免火化"):
                if person.family_claims:
                    mode = ask("家属方案 [1]依法批准的少数民族安葬地 [2]合法公墓遗体墓位：", {"1", "2"}, "1")
                    destination = "依法批准的少数民族安葬地" if mode == "1" else "合法公墓遗体墓位"
                    person.burial_result = f"家属签收遗体并安葬于{destination}，位置和回执附卷"
                else:
                    person.burial_result = "逾期无人领取；看守所通知民政部门办理公益遗体安葬"
            elif person.family_claims:
                mode = ask(
                    "家属选择 [1]公益骨灰堂格位 [2]公墓节地墓位 [3]树／花／草坪生态葬 [4]海葬：",
                    {"1", "2", "3", "4"},
                    "1",
                )
                destination = {
                    "1": "公益骨灰堂格位",
                    "2": "合法公墓节地墓位",
                    "3": "依法划定的生态安葬区域",
                    "4": "民政部门组织的骨灰海葬",
                }[mode]
                person.burial_result = f"家属领取骨灰并选择{destination}，证明和签收回执附卷"
            else:
                mode = ask("公益处置 [1]骨灰堂格位 [2]节地生态安葬：", {"1", "2"}, "1")
                destination = "公益骨灰堂格位" if mode == "1" else "依法划定的节地生态安葬区域"
                person.burial_result = f"逾期无人领取；看守所通知有关单位安放于{destination}并取得书面说明"
            person.body_location = person.burial_result
            state.burials_completed += 1
            change_metric(state, "care", 5)
            result = person.burial_result
        else:
            person.stage = Stage.CLOSED
            person.outcome = f"玩家执行后的全部事务闭环；{person.burial_result}"
            state.closed_cases += 1
            state.add_log(f"{person.name}从执行、收殓、尸检到安葬全部闭环，卷宗归档。")
            change_metric(state, "records", 6)
            result = "原始文书、电子索引、影像保存期限、财物和安葬位置全部核对，卷宗正式归档。"
        person.after_tasks[key] = True
        person.history.append(f"{state.today.isoformat()} 身后事项：{result}")
        change_metric(state, "records", 3)
        show_action_result(state, None, before, result)
        if person.stage is Stage.CLOSED:
            return


def action_postmortem(state: GameState) -> None:
    while True:
        clear()
        banner("遗体善后")
        mortuary = sum(d.stage is Stage.MORTUARY for d in state.detainees)
        funeral = sum(d.stage is Stage.AFTERCARE for d in state.detainees)
        panel(
            "业务入口",
            [
                f"1. 遗体处理（{mortuary}件）",
                f"2. 火化归档（{funeral}件）",
                "[Enter] 返回工作台",
            ],
            Ink.MAGENTA,
        )
        command = ask("选择：", {"", "1", "2"})
        if not command:
            return
        if command == "1":
            action_mortuary(state)
        else:
            action_aftercare(state)


def action_logistics_items(state: GameState) -> None:
    clear()
    banner("男子看守所后勤、队伍与预算")
    panel(
        "库存与队伍",
        [
            f"经费：{money(state.funds)}    伙食：{state.food_stock}份    药械：{state.medicine_stock}单位",
            "男式被服：" + " ".join(f"{name}{count}" for name, count in state.clothing_stock.items()),
            "男用卫生理容：" + " ".join(f"{name}{count}" for name, count in state.hygiene_stock.items()),
            "男性号型戒具：" + " ".join(f"{name}{count}" for name, count in state.restraint_stock.items()),
            "男尸收殓：" + " ".join(f"{name}{count}" for name, count in state.mortuary_stock.items()),
            f"可用警力：{gauge(state.staff_available)}    队伍士气：{gauge(state.morale)}",
            f"设施状态：{gauge(state.facility_condition)}    放风场：{gauge(state.yard_condition)}",
            "男性专用设施：" + " ".join(f"{name}{value}" for name, value in state.male_facilities.items()),
        ],
    )
    options = [
        "1. 采购成年男性体格分级伙食 100 份（¥1,600）",
        "2. 补充常用药械 60 单位（¥2,200）",
        "3. 维修男子监室、小便池／蹲便、给排水、照明与门禁（¥2,800／约35分钟）",
        "4. 安排轮休与心理支持（¥700／约35分钟）",
        "5. 开展规范执法与文书培训（¥1,200／约35分钟）",
        "6. 申请上级专项经费（约35分钟／有不确定性）",
        "7. 补充男式被服：所服20、平角内裤20、布鞋10、被褥10、冬衣8（¥3,200）",
        "8. 补充男尸收殓包：遗体袋4、封签8、男式殓衣4、骨灰盒4、防护包6（¥2,900）",
        "9. 集中维修男子放风场围栏、力量器材、排水与监控（¥1,800／约35分钟）",
        "10. 补充男用洗漱包12、剃须刀18、理发耗材12、浴巾12（¥1,650）",
        "11. 选择并整修一处男性专用设施（¥1,400／约35分钟）",
    ]
    panel("后勤事项", options)
    command = ask("选择；直接回车返回：", {"", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"})
    if not command:
        return
    if command == "1":
        if spend(state, 1600, "伙食采购"):
            state.food_stock += 100
            state.add_log("完成合规伙食采购与入库验收。")
            print(color("伙食已入库。", Ink.GREEN))
    elif command == "2":
        if spend(state, 2200, "药械采购"):
            state.medicine_stock += 60
            state.add_log("常用药械完成补库。")
            print(color("药械已入库。", Ink.GREEN))
    elif command == "3":
        if spend(state, 2800, "设施维修"):
            if use_action(state, "组织监区设施集中维修"):
                change_metric(state, "facility_condition", 22)
                change_metric(state, "safety", 5)
            else:
                state.funds += 2800
    elif command == "4":
        if spend(state, 700, "轮休与心理支持"):
            if use_action(state, "安排民警轮休与心理支持"):
                change_metric(state, "staff_available", 12)
                change_metric(state, "morale", 10)
            else:
                state.funds += 700
    elif command == "5":
        if spend(state, 1200, "规范执法培训"):
            if use_action(state, "开展规范执法与文书培训"):
                change_metric(state, "compliance", 8)
                change_metric(state, "records", 8)
                change_metric(state, "morale", 3)
            else:
                state.funds += 1200
    elif command == "6":
        if use_action(state, "向市公安局申请监管场所专项经费"):
            if state.chance(0.62):
                grant = state.randint(2800, 6200)
                state.funds += grant
                print(color(f"申请获批，专项经费 ¥{grant:,} 已下达。", Ink.GREEN))
            else:
                print(color("本轮未获批；上级要求补充绩效材料。", Ink.YELLOW))
                change_metric(state, "records", 1)
    elif command == "7":
        if spend(state, 3200, "被服补库"):
            additions = {"男式所服": 20, "平角内裤": 20, "男式布鞋": 10, "被褥": 10, "男式冬衣": 8}
            for name, amount in additions.items():
                state.clothing_stock[name] += amount
            state.add_log("完成男式被服整包采购，按胸围、腰围和鞋码分架验收。")
            print(color("男式被服已经入库。", Ink.GREEN))
    elif command == "8":
        if spend(state, 2900, "男尸收殓物资补库"):
            additions = {"遗体袋": 4, "身份封签": 8, "男式殓衣": 4, "骨灰盒": 4, "防护包": 6}
            for name, amount in additions.items():
                state.mortuary_stock[name] += amount
            state.add_log("成年男性遗体袋、男式殓衣、身份封签、骨灰容器和防护物资验收入库。")
            print(color("男尸收殓物资已经入库。", Ink.GREEN))
    elif command == "9":
        if spend(state, 1800, "放风场维修"):
            if use_action(state, "集中维修放风场安全设施"):
                state.yard_condition = clamp(state.yard_condition + 28)
                state.male_facilities["男子放风场"] = clamp(state.male_facilities["男子放风场"] + 28)
                change_metric(state, "safety", 5)
            else:
                state.funds += 1800
    elif command == "10":
        if spend(state, 1650, "男用洗浴理容物资补库"):
            additions = {"男用洗漱包": 12, "一次性剃须刀": 18, "平头理发耗材": 12, "浴巾": 12}
            for name, amount in additions.items():
                state.hygiene_stock[name] += amount
            state.add_log("男用洗漱包、一次性剃须刀、平头理发耗材和浴巾完成消毒验收。")
            print(color("男用卫生理容物资已经入库。", Ink.GREEN))
    elif command == "11":
        facilities = list(state.male_facilities)
        panel("选择设施", [f"{index}. {name}（{state.male_facilities[name]}/100）" for index, name in enumerate(facilities, 1)])
        raw = ask("设施序号；直接回车取消：")
        if not raw.isdigit() or not 1 <= int(raw) <= len(facilities):
            pause()
            return
        name = facilities[int(raw) - 1]
        if spend(state, 1400, f"整修{name}"):
            if use_action(state, f"整修男性专用设施：{name}"):
                state.male_facilities[name] = clamp(state.male_facilities[name] + 30)
                change_metric(state, "facility_condition", 5)
                change_metric(state, "safety", 2)
                state.add_log(f"{name}完成专项整修并重新开放。")
            else:
                state.funds += 1400
    pause()


def choice_known_line(
    state: GameState,
    contact: ContactRecord,
    definition: ChoiceDefinition,
    person: Optional[Detainee] = None,
) -> str:
    available, reason = choice_availability(state, contact, definition, person)
    costs: list[str] = [f"约{definition.known_minutes}分钟"]
    if definition.public_cost:
        costs.append(f"公账¥{definition.public_cost:,}")
    if definition.secret_cost:
        costs.append(f"秘密账¥{definition.secret_cost:,}")
    if definition.known_staff:
        costs.append(f"警力{definition.known_staff}%")
    status = "" if available else f"｜不可用：{reason}"
    return f"{definition.label}｜{'｜'.join(costs)}｜{definition.immediate_benefit}{status}"


def run_contact_business(
    state: GameState,
    contact: ContactRecord,
    person: Optional[Detainee] = None,
) -> None:
    if contact.role in {"family", "lawyer"} and person is None:
        title = "家属事项 · 选择关联人员" if contact.role == "family" else "律师事项 · 选择关联人员"
        person = select_detainee(
            state,
            lambda item: item.in_custody,
            title,
        )
        if person is None:
            return
    elif contact.role == "mortuary" and person is None:
        person = select_detainee(
            state,
            lambda item: item.stage in {Stage.MORTUARY, Stage.AFTERCARE},
            "殡葬事项 · 选择遗体",
        )
        if person is None:
            return
    definitions = contact_choices(contact.role)
    if not definitions:
        clear()
        banner(f"关系网 · {CONTACT_ROLE_LABELS[contact.role]}")
        panel(
            "关系档案",
            [
                f"{contact.name}｜{contact.title}",
                contact.speech_style,
                "关系档案存在，但本角色当前没有可办理事项。",
            ],
            Ink.YELLOW,
        )
        pause()
        return
    while True:
        clear()
        banner(f"关系网 · {CONTACT_ROLE_LABELS[contact.role]}")
        panel(
            "关系档案",
            [
                f"{contact.cid}  {contact.name}｜{contact.title}",
                contact.speech_style,
                f"关系{contact.relationship}  贪念{contact.greed}  戒心{contact.caution}",
                f"对方把柄{contact.leverage}  手中筹码{contact.player_leverage}  欠情{contact.favor_debt}",
                f"知情：{len(contact.known_secrets)}项  承诺：{len(contact.promises)}项  "
                f"冷却至：第{contact.cooldown_until}日",
                *(
                    [f"关联人员：{person.uid} {person.name}｜案件关注{person.case_attention}"]
                    if person else []
                ),
            ],
            Ink.MAGENTA,
        )
        panel(
            "可办事项",
            [
                f"{index}. {choice_known_line(state, contact, definition, person)}"
                for index, definition in enumerate(definitions, 1)
            ] + ["[Enter] 返回关系网"],
            Ink.CYAN,
        )
        command = ask("选择：")
        if not command:
            return
        if not command.isdigit() or not 1 <= int(command) <= len(definitions):
            continue
        definition = definitions[int(command) - 1]
        available, reason = choice_availability(state, contact, definition, person)
        if not available:
            panel("当前不可用", [reason], Ink.YELLOW)
            pause()
            continue
        panel(
            f"事项详情｜{definition.label}",
            [
                f"立即收益：{definition.immediate_benefit}",
                "已知风险：" + "；".join(definition.known_risks),
                "暗线做法：" + (
                    DARK_PRACTICE_LABELS[definition.practice_id]
                    if definition.practice_id else "无，按公开程序办理"
                ),
            ],
            Ink.YELLOW if definition.is_dark else Ink.CYAN,
        )
        if definition.is_dark and not confirm(f"确认办理“{definition.label}”？", False):
            continue
        before = action_snapshot(state, person)
        result = resolve_contact_choice(
            state,
            contact.cid,
            definition.option_id,
            person.uid if person else "",
        )
        if not result.get("ok"):
            panel("未办理", [result.get("reason", "条件不足")], Ink.YELLOW)
            pause()
            continue
        reactions = [result["contact_reaction"]]
        if result.get("person_reaction"):
            reactions.append(result["person_reaction"])
        show_action_result(
            state,
            person,
            before,
            result["summary"],
            grade=result["grade"],
            reaction_lines=reactions,
            discoveries=result["discoveries"],
            risks=result["risks"],
            tone=Ink.YELLOW if result["grade"] != "成功" else Ink.GREEN,
        )
        return


def action_relationship_network(state: GameState) -> None:
    while True:
        clear()
        banner("后勤预算 · 关系网")
        open_orders = sum(
            item.status != "已结" and item.kind != "旧待办"
            for item in state.work_orders
        )
        panel(
            "关系态势",
            [
                f"秘密账：¥{state.secret_funds:,}    腐败热度：{state.corruption_heat}    "
                f"证据压力：{state.evidence_pressure}",
                f"知情人员：{state.staff_knowledge}    黑函／要挟：{state.blackmail_pressure}    "
                f"未结关系工单：{open_orders}",
                "六类关系人均可办理；保护、人情和把柄会直接进入调查链，不会无条件替你消除后果。",
            ],
            Ink.MAGENTA,
        )
        lines = []
        for index, contact in enumerate(state.contacts, 1):
            implemented = "可办理" if contact_choices(contact.role) else "仅档案"
            lines.append(
                f"{index}. {CONTACT_ROLE_LABELS[contact.role]}｜{contact.name}｜"
                f"关系{contact.relationship} 对方把柄{contact.leverage} 手中筹码{contact.player_leverage}｜{implemented}"
            )
        panel("关系人", lines + ["[Enter] 返回后勤预算"], Ink.CYAN)
        command = ask("选择关系人：")
        if not command:
            return
        if command.isdigit() and 1 <= int(command) <= len(state.contacts):
            run_contact_business(state, state.contacts[int(command) - 1])


def close_relation_work_order(state: GameState, order: WorkOrder) -> None:
    order.status = "已结"
    order.stage = "完成"
    for entry in state.ledger_entries:
        if entry.work_order_id == order.order_id:
            entry.status = "工单已结／仍留痕"
    if order.legacy_text in state.pending_tasks:
        state.pending_tasks.remove(order.legacy_text)


def resolve_relation_work_order(state: GameState, order: WorkOrder, mode: str) -> dict:
    if order.status == "已结" or order.stage != "待办理":
        return {"ok": False, "reason": "工单尚未触发或已经办结"}
    contact = contact_by_id(state, order.contact_id)
    person = next((item for item in state.detainees if item.uid == order.subject_id), None)
    if mode == "correct":
        if not commit_business(state, cost=480, minutes=30, label=f"公开补正{order.kind}"):
            return {"ok": False, "reason": "公账或时间不足"}
        change_metric(state, "evidence_pressure", -6)
        change_metric(state, "procedure", 4)
        change_metric(state, "records", 3)
        if contact:
            contact.relationship = clamp(contact.relationship - 3)
        if person:
            person.record = clamp(person.record + 3)
            person.rights = clamp(person.rights + 2)
        close_relation_work_order(state, order)
        summary = "公开补正、重新登记并承担当前成本，工单已经闭环。"
        grade = "有代价的成功"
    elif mode == "influence":
        if state.secret_funds < 220:
            return {"ok": False, "reason": "秘密账不足¥220"}
        if not commit_business(state, cost=0, minutes=15, label=f"关系协调{order.kind}"):
            return {"ok": False, "reason": "值班时间不足"}
        followup = create_work_order(
            state, kind="关系回请", source=f"处理{order.order_id}", due_day=state.day + 6,
            contact=contact, person=person, priority="普通",
            known_costs=["关系人将要求回报", "新的资金流可被追查"],
        )
        post_ledger_entry(
            state, source=f"关系协调/{order.kind}", amount=-220,
            handler=contact.name if contact else "关系经办人",
            witnesses=[contact.name if contact else "关系经办人"], evidence=14,
            promise="六日内接受一次关系回请", work_order=followup,
        )
        change_metric(state, "evidence_pressure", -4)
        change_metric(state, "blackmail_pressure", -2)
        change_metric(state, "corruption_heat", 4)
        if contact:
            contact.relationship = clamp(contact.relationship + 4)
            contact.leverage = clamp(contact.leverage + 5)
        record_dark_practice(
            state, "influence", collaborator=contact.name if contact else "关系经办人",
            witness="工单经办人", evidence=6, unresolved=followup.kind,
        )
        close_relation_work_order(state, order)
        summary = "当前工单被关系协调压下，同时生成一笔必须偿还的回请。"
        grade = "有代价的成功"
    else:
        if not commit_business(state, cost=0, minutes=10, label=f"继续压住{order.kind}"):
            return {"ok": False, "reason": "值班时间不足"}
        change_metric(state, "evidence_pressure", -1)
        change_metric(state, "blackmail_pressure", 5)
        change_metric(state, "darkness", 3)
        if contact:
            contact.leverage = clamp(contact.leverage + 6)
        record_dark_practice(
            state, "silence", collaborator=contact.name if contact else "关系经办人",
            witness="原工单知情人", evidence=7, unresolved=order.kind,
        )
        order.stage = "等待触发"
        order.due_day = state.day + 3
        order.history.append(f"第{state.day}日继续压住；第{order.due_day}日再次触发。")
        if order.legacy_text in state.pending_tasks:
            state.pending_tasks.remove(order.legacy_text)
        order.legacy_text = ""
        summary = "眼前追问被压住三日，但要挟、把柄和再次触发风险上升。"
        grade = "部分完成"
    order.history.append(f"第{state.day}日处理：{summary}")
    state.add_log(f"关系工单{order.order_id}：{summary}")
    return {"ok": True, "summary": summary, "grade": grade}


def action_relation_work_orders(state: GameState, focus_id: str = "") -> None:
    while True:
        due = [
            item for item in state.work_orders
            if item.status != "已结" and item.stage == "待办理" and item.kind != "旧待办"
        ]
        clear()
        banner("关系网 · 未结工单")
        panel(
            "待办理",
            [
                f"{index}. {item.order_id}｜{item.priority}｜{item.kind}｜来源：{item.source}"
                for index, item in enumerate(due, 1)
            ] or ["当前没有已经触发的关系工单。"],
            Ink.RED if due else Ink.GREEN,
        )
        if not due:
            pause()
            return
        if focus_id:
            selected = next((item for item in due if item.order_id == focus_id), None)
            focus_id = ""
            if selected is None:
                pause()
                return
        else:
            command = ask("输入工单序号；直接回车返回：")
            if not command:
                return
            if not command.isdigit() or not 1 <= int(command) <= len(due):
                continue
            selected = due[int(command) - 1]
        panel(
            f"工单详情｜{selected.order_id}",
            [
                f"事项：{selected.kind}    来源：{selected.source}    保密：{selected.secrecy}",
                "已知代价：" + ("；".join(selected.known_costs) or "待判断"),
                *selected.history[-3:],
            ],
            Ink.YELLOW,
        )
        panel(
            "处置",
            [
                "1. 公开补正｜30分钟｜公账¥480｜真正降低证据并闭环",
                "2. 关系协调｜15分钟｜秘密账¥220｜暂时压下并欠一笔回请",
                "3. 继续压住｜10分钟｜三日后再触发｜要挟与把柄上升",
                "[Enter] 返回工单列表",
            ],
        )
        command = ask("决定：", {"", "1", "2", "3"})
        if not command:
            continue
        before = action_snapshot(state)
        result = resolve_relation_work_order(
            state, selected, {"1": "correct", "2": "influence", "3": "suppress"}[command]
        )
        if not result["ok"]:
            panel("未办理", [result["reason"]], Ink.YELLOW)
            pause()
            continue
        show_action_result(
            state, None, before, result["summary"], grade=result["grade"],
            risks=["关系交易的材料与知情人不会因工单关闭而自动消失"],
            tone=Ink.YELLOW,
        )


def show_secret_ledger(state: GameState) -> None:
    while True:
        clear()
        banner("后勤预算 · 秘密账")
        entries = state.ledger_entries[-12:]
        panel(
            "账外流水",
            [
                f"{item.entry_id}｜第{item.day}日｜{item.source}｜"
                f"{item.amount:+,}｜经办{item.handler}｜证据{item.evidence}｜{item.status}"
                for item in entries
            ] or ["尚无秘密资金流水。"],
            Ink.YELLOW,
        )
        panel(
            "暗线能力",
            [
                f"{item.label}｜熟练{item.mastery}｜使用{item.uses}｜证据{item.evidence}｜"
                f"参与{len(item.collaborators)}人"
                for item in state.dark_practices.values()
            ],
            Ink.MAGENTA,
        )
        waiting = sum(
            item.status != "已结" and item.stage == "等待触发" and item.kind != "旧待办"
            for item in state.work_orders
        )
        due = sum(
            item.status != "已结" and item.stage == "待办理" and item.kind != "旧待办"
            for item in state.work_orders
        )
        panel(
            "操作",
            [
                f"1. 未结工单｜已触发{due}｜等待后果{waiting}",
                "2. 选择审计｜查看已覆盖与未覆盖业务",
                "[Enter] 返回后勤预算",
            ],
            Ink.CYAN,
        )
        command = ask("选择：", {"", "1", "2"})
        if not command:
            return
        if command == "1":
            action_relation_work_orders(state)
        else:
            panel(
                "全局负面选择审计",
                [
                    f"{'✓' if option_ids else '○'} {domain}｜"
                    f"{'已覆盖' if option_ids else '等待后续逐项接入'}"
                    for domain, option_ids in NEGATIVE_CHOICE_AUDIT.items()
                ],
                Ink.YELLOW,
            )
            violations = dark_choice_contract_violations()
            panel("契约校验", violations or ["已实现的负面选择均有即时收益和至少两类具体成本。"])
            pause()


def action_logistics(state: GameState) -> None:
    while True:
        clear()
        banner("男子看守所后勤、队伍与预算")
        panel(
            "预算总览",
            [
                f"公账：{money(state.funds)}    秘密账：¥{state.secret_funds:,}    "
                f"腐败热度：{state.corruption_heat}",
                f"警力：{state.staff_available}    士气：{state.morale}    "
                f"知情人员：{state.staff_knowledge}",
            ],
            Ink.CYAN,
        )
        panel(
            "业务入口",
            [
                "1. 采购设施",
                "2. 劳动专账",
                "3. 关系网",
                "4. 秘密账",
                "5. 调查应对",
                "[Enter] 返回工作台",
            ],
        )
        command = ask("选择：", {"", "1", "2", "3", "4", "5"})
        if not command:
            return
        if command == "1":
            action_logistics_items(state)
        elif command == "2":
            action_labor(state)
        elif command == "3":
            action_relationship_network(state)
        elif command == "4":
            show_secret_ledger(state)
        elif state.investigation_stage:
            investigation_response(state)
        else:
            panel("当前没有调查", ["关系网和秘密账仍会累积证据、知情人及延迟工单。"], Ink.GREEN)
            pause()


def resolve_execution_deadline(state: GameState, person: Detainee) -> None:
    if person.execution_ready:
        person.stage = Stage.EXECUTION
        person.days_in_stage = 0
        person.event_due = 0
        person.execution_tasks = {key: False for key in EXECUTION_TASK_LABELS}
        person.execution_started = False
        person.execution_method = "待玩家选择"
        person.execution_site = "待玩家选择"
        person.execution_operator = "待指定"
        person.execution_fault = "无"
        person.execution_attempts = 0
        person.outcome = "七日清单齐备，执行权等待玩家接管"
        person.history.append(f"{state.today.isoformat()} 七日清单届满，玩家执行日待启动。")
        state.add_log(f"{person.name}进入玩家执行日；不会自动执行，须由玩家逐步完成。")
        change_metric(state, "compliance", 4)
        change_metric(state, "records", 4)
    else:
        missing = [label for key, label in EXEC_TASK_LABELS.items() if not person.exec_tasks[key]]
        person.stage = Stage.STAYED
        person.days_in_stage = 0
        person.event_due = stage_wait(state, Stage.STAYED)
        person.outcome = "执行衔接材料存在重大疑点，上级收回命令并等待复核"
        person.history.append(f"{state.today.isoformat()} 衔接期限届满但清单不完整：{'；'.join(missing)}")
        state.stays_reported += 1
        state.major_incidents += 1
        change_metric(state, "compliance", -11)
        change_metric(state, "records", -9)
        state.add_log(f"严重：{person.name}执行衔接清单不完整，上级收回命令并冻结执行。")


def resolve_case_stage(state: GameState, person: Detainee) -> None:
    if person.stage is Stage.APPEAL:
        person.stage = Stage.SECOND
        person.event_due = stage_wait(state, Stage.SECOND)
        person.days_in_stage = 0
        person.outcome = "进入二审审理；所方继续保障会见、提讯和医疗"
        state.add_log(f"{person.name}案进入二审节点。")
        return
    if person.stage is Stage.SECOND:
        protection = (person.rights + person.record) / 200 + min(0.15, person.case_attention * 0.015)
        roll = state.rng().random()
        if roll < 0.10 + protection * 0.10:
            person.stage = Stage.RETRIAL
            person.event_due = stage_wait(state, Stage.RETRIAL)
            person.outcome = "二审裁定发回重审"
        elif roll < 0.18 + protection * 0.12:
            person.stage = Stage.REPRIEVED
            person.event_due = stage_wait(state, Stage.REPRIEVED)
            person.outcome = "二审依法改判，等待交付监狱"
        else:
            person.stage = Stage.SPC_REVIEW
            person.event_due = stage_wait(state, Stage.SPC_REVIEW)
            person.outcome = "死刑裁判送交终审复核机关"
        person.days_in_stage = 0
        state.add_log(f"{person.name}二审节点更新：{person.stage.value}。")
        return
    if person.stage is Stage.SPC_REVIEW:
        safeguard = (
            (person.rights - 50) * 0.002 + (person.record - 50) * 0.002
            + min(0.12, person.case_attention * 0.01)
            + (0.04 if person.review_questioned else 0)
        )
        roll = state.rng().random()
        if roll < 0.15 + max(0, safeguard):
            person.stage = Stage.RETRIAL
            person.event_due = stage_wait(state, Stage.RETRIAL)
            person.outcome = "最高法裁定不予核准，撤销原判并发回重审"
        elif roll < 0.23 + max(0, safeguard):
            person.stage = Stage.REPRIEVED
            person.event_due = stage_wait(state, Stage.REPRIEVED)
            person.outcome = "复核后依法改判，等待交付监狱"
        else:
            person.stage = Stage.APPROVED
            person.event_due = 7
            person.outcome = "终审核准；红头执行命令送达看守所"
            person.exec_tasks = {key: False for key in EXEC_TASK_LABELS}
            person.execution_tasks = {key: False for key in EXECUTION_TASK_LABELS}
            person.execution_started = False
            person.executed = False
            person.death_verified = False
            person.execution_method = "待玩家选择"
            person.execution_site = "待玩家选择"
            person.execution_operator = "待指定"
            person.execution_fault = "无"
            person.execution_attempts = 0
        person.days_in_stage = 0
        state.add_log(f"{person.name}最高法复核结果送达：{person.outcome}。")
        return
    if person.stage is Stage.RETRIAL:
        if state.chance(0.48 + min(0.2, person.case_attention * 0.02)):
            person.stage = Stage.REPRIEVED
            person.event_due = stage_wait(state, Stage.REPRIEVED)
            person.outcome = "重审后改判，等待交付监狱"
        else:
            person.stage = Stage.APPEAL
            person.event_due = stage_wait(state, Stage.APPEAL)
            person.outcome = "重审作出新判决，重新进入上诉审程序"
        person.days_in_stage = 0
        state.add_log(f"{person.name}重审节点更新：{person.outcome}。")
        return
    if person.stage is Stage.STAYED:
        if state.chance(0.66):
            person.stage = Stage.RETRIAL
            person.event_due = stage_wait(state, Stage.RETRIAL)
            person.outcome = "最高法审查停止事由后不予核准，发回重审"
        else:
            person.stage = Stage.APPROVED
            person.event_due = 7
            person.exec_tasks = {key: False for key in EXEC_TASK_LABELS}
            person.execution_tasks = {key: False for key in EXECUTION_TASK_LABELS}
            person.execution_started = False
            person.executed = False
            person.death_verified = False
            person.execution_method = "待玩家选择"
            person.execution_site = "待玩家选择"
            person.execution_operator = "待指定"
            person.execution_fault = "无"
            person.execution_attempts = 0
            person.outcome = "叫停事由被排除，重新签发玩家执行命令"
        person.days_in_stage = 0
        state.add_log(f"{person.name}停止执行核查结果：{person.outcome}。")
        return
    if person.stage is Stage.REPRIEVED:
        person.stage = Stage.CLOSED
        person.outcome += "；交付监狱执行完毕"
        state.closed_cases += 1
        state.prison_transfers += 1
        change_metric(state, "records", 3)
        state.add_log(f"{person.name}依法改判并交付监狱，本所卷宗归档。")


def daily_case_updates(state: GameState) -> None:
    for person in list(state.active_detainees):
        person.days_held += 1
        person.days_in_stage += 1
        if person.stage is Stage.INTAKE:
            if person.days_in_stage > 1 and not person.intake_complete:
                change_metric(state, "compliance", -1)
                person.mental = clamp(person.mental - 1)
            continue
        if person.stage in {Stage.MORTUARY, Stage.AFTERCARE}:
            if person.days_in_stage > 9 and not person.after_tasks["family"]:
                if person.stage is Stage.AFTERCARE:
                    change_metric(state, "records", -1)
            continue
        if person.stage is Stage.EXECUTION:
            if person.days_in_stage > 0:
                change_metric(state, "compliance", -2)
                change_metric(state, "records", -1)
                state.add_log(f"警告：{person.name}执行日勤务尚未完成；须立即办理或依法报告停止。")
            continue
        if person.stage is Stage.CLOSED:
            continue
        if person.event_due > 0:
            person.event_due -= 1
        if person.stage is Stage.APPROVED and person.event_due <= 0:
            resolve_execution_deadline(state, person)
        elif person.event_due <= 0:
            resolve_case_stage(state, person)


def event_medical(state: GameState) -> None:
    candidates = [d for d in state.in_custody_detainees if d.stage is not Stage.EXECUTION]
    if not candidates:
        return
    person = state.choice(candidates)
    crisis = state.choice([
        "出现胸闷、出汗和意识模糊",
        "出现急性尿潴留和剧烈下腹不适",
        "既往腹股沟疝突然加重并伴持续疼痛",
        "出现泌尿系统感染、高热和意识迟钝",
    ])
    clear()
    banner("突发值班事件")
    panel("成年男性夜间急症", [f"{person.name}{crisis}，值班医生建议立即升级处置。"], Ink.RED)
    panel("选择", ["1. 启动绿色通道，武警／民警押解至定点医院（¥900）", "2. 联系急救团队入所会诊并连续监护（¥520）"])
    command = ask("决定：", {"1", "2"}, "1")
    if command == "1" and spend(state, 900, "定点医院急救"):
        person.health = clamp(person.health + 18)
        person.record = clamp(person.record + 6)
        person.male_health_status = "男性急症经定点医院处置，转入专项随访"
        change_metric(state, "care", 6)
        change_metric(state, "staff_available", -5)
        result = "绿色通道处置及时，完成双人押解和全程交接。"
    elif spend(state, 520, "入所急救会诊"):
        person.health = clamp(person.health + 10)
        person.male_health_status = "男性急症经入所会诊处置，转入重点巡诊"
        change_metric(state, "care", 3)
        result = "急救团队到所处置，人员转入重点巡诊名单。"
    else:
        person.health = clamp(person.health - 12)
        change_metric(state, "care", -7)
        result = "经费调度失败，依靠现有力量处置，医疗风险上升。"
    person.history.append(f"{state.today.isoformat()} {result}")
    state.add_log(f"夜间急症：{person.name}。{result}")
    pause()


def event_file_mismatch(state: GameState) -> None:
    candidates = [d for d in state.in_custody_detainees if d.stage not in {Stage.INTAKE, Stage.EXECUTION}]
    if not candidates:
        return
    person = state.choice(candidates)
    clear()
    banner("突发值班事件")
    panel("文书疑点", [f"档案员发现{person.name}的一份送达回证日期与电子台账相差一天。实体裁判内容不变，但期限链条需要确认。"], Ink.YELLOW)
    panel("选择", ["1. 立即封存副本，向法院核验并补正说明（¥160）", "2. 启动全所同类文书专项复核（¥480，额外提升台账）"])
    command = ask("决定：", {"1", "2"}, "1")
    cost = 160 if command == "1" else 480
    if spend(state, cost, "文书核查"):
        person.record = clamp(person.record + (8 if command == "1" else 14))
        change_metric(state, "records", 4 if command == "1" else 8)
        change_metric(state, "compliance", 3)
        result = "法院回函确认并完成补正；原件、副本和说明一并附卷。"
    else:
        person.record = clamp(person.record - 8)
        change_metric(state, "records", -5)
        result = "经费不足导致核查延后，值班台账留下未决项。"
    person.history.append(f"{state.today.isoformat()} {result}")
    state.add_log(f"{person.name}文书日期疑点：{result}")
    pause()


def event_family(state: GameState) -> None:
    candidates = [d for d in state.in_custody_detainees if d.stage not in {Stage.INTAKE, Stage.EXECUTION}]
    if not candidates:
        return
    person = state.choice(candidates)
    clear()
    banner("突发值班事件")
    panel("家属来访", [f"{person.name}的近亲属从外地赶到，情绪激动，希望递交生活用品、信件并查询会见程序。"], Ink.YELLOW)
    panel("选择", ["1. 由接待民警逐项核验，书面告知并登记转交（¥120）", "2. 联合法援、法院诉服窗口进行一次性答复（¥320）"])
    command = ask("决定：", {"1", "2"}, "1")
    cost = 120 if command == "1" else 320
    if spend(state, cost, "家属接待"):
        person.family_status = "家属联系有效，来访材料已依法登记"
        person.mental = clamp(person.mental + (5 if command == "1" else 9))
        person.rights = clamp(person.rights + (4 if command == "1" else 8))
        change_metric(state, "care", 3)
        result = "接待过程平稳，材料去向和会见规则均书面告知。"
    else:
        change_metric(state, "morale", -2)
        result = "接待资源紧张，家属等待时间过长，已登记后续回访。"
    state.add_log(f"家属接待：{person.name}。{result}")
    pause()


def event_facility(state: GameState) -> None:
    clear()
    banner("突发值班事件")
    panel("暴雨渗水", ["持续暴雨导致男监淋浴盥洗间外的管线井倒灌，男子监区走廊出现积水，门禁暂未受影响。"], Ink.YELLOW)
    panel("选择", ["1. 立即转移相关监室并抢修（¥1,300）", "2. 启用备用排水和临时隔离，次日统筹维修（¥480）"])
    command = ask("决定：", {"1", "2"}, "1")
    cost = 1300 if command == "1" else 480
    if spend(state, cost, "排水抢修"):
        if command == "1":
            change_metric(state, "facility_condition", 5)
            change_metric(state, "safety", 4)
            state.male_facilities["男监淋浴盥洗间"] = clamp(state.male_facilities["男监淋浴盥洗间"] + 4)
            result = "人员转移、清点和抢修均完成，未发生脱管。"
        else:
            change_metric(state, "facility_condition", -3)
            change_metric(state, "staff_available", -3)
            state.male_facilities["男监淋浴盥洗间"] = clamp(state.male_facilities["男监淋浴盥洗间"] - 5)
            result = "临时措施有效，但维修需求进入明日红色清单。"
    else:
        change_metric(state, "facility_condition", -12)
        change_metric(state, "safety", -7)
        state.male_facilities["男监淋浴盥洗间"] = clamp(state.male_facilities["男监淋浴盥洗间"] - 14)
        result = "经费不足，只能依靠人工排水，设施风险显著上升。"
    state.add_log(f"暴雨渗水：{result}")
    pause()


def event_staff(state: GameState) -> None:
    clear()
    banner("突发值班事件")
    panel("队伍负荷", ["连续夜班后，两名管教民警出现明显疲劳。今晚恰有法院远程提讯和值班巡诊重叠。"], Ink.YELLOW)
    panel("选择", ["1. 从机关临时调警并支付保障费用（¥650）", "2. 调整内部轮班，暂停非紧急行政会议（¥180）"])
    command = ask("决定：", {"1", "2"}, "2")
    cost = 650 if command == "1" else 180
    if spend(state, cost, "勤务调整"):
        change_metric(state, "staff_available", 9 if command == "1" else 5)
        change_metric(state, "morale", 5 if command == "1" else 7)
        result = "勤务重新编组，关键岗位保持双人值守。"
    else:
        change_metric(state, "staff_available", -7)
        change_metric(state, "morale", -5)
        result = "增援未落实，疲劳风险进入次日重点交接。"
    state.add_log(f"夜班负荷：{result}")
    pause()


def event_violation(state: GameState) -> None:
    candidates = [d for d in state.in_custody_detainees if not d.violation_pending]
    if not candidates:
        return
    person = state.choice(candidates)
    facts = [
        ("多次拒不服从合理点名并扰乱监室秩序", 1),
        ("故意损坏监室照明保护罩", 2),
        ("利用体格优势控制男子监室秩序、欺侮同监人员并发生打斗", 3),
        ("藏匿违禁物品并出现脱逃准备迹象", 4),
    ]
    fact, level = state.choice(facts)
    person.violation_pending = fact
    person.violation_severity = level
    person.violation_evidence = state.randint(34, 76)
    person.discipline_reviewed = False
    person.discipline_status = "违纪事实待调查"
    clear()
    banner("男子监区纪律事件")
    panel(
        "待调查事实",
        [
            f"{person.name}：{fact}",
            "目前只是值班线索。必须核对视频、物证、记录并听取本人陈述，才能决定是否处分。",
        ],
        Ink.YELLOW,
    )
    state.add_log(f"{person.name}出现一宗监规违纪线索，已经登记待调查。")
    pause()


def event_force(state: GameState) -> None:
    candidates = [d for d in state.in_custody_detainees if not d.force_incident]
    if not candidates:
        return
    person = state.choice(candidates)
    incident, level = state.choice([
        ("情绪激动并以头部撞击墙面，存在即时自伤危险", 2),
        ("持破损塑料片威胁同监室人员", 3),
        ("堵住监室门并砸毁固定设施", 3),
        ("押解通道内突然冲撞警戒线，疑似脱逃", 4),
    ])
    person.force_incident = incident
    person.force_level = level
    person.force_medical_done = False
    resolve_force_case(state, person, free=True)


def event_private_relationship(state: GameState) -> None:
    """少量成人同性支线：处理关系、隐私与胁迫风险，不展开露骨行为。"""
    candidates = [d for d in state.in_custody_detainees if d.stage is not Stage.EXECUTION]
    if len(candidates) < 2:
        return
    first = state.choice(candidates)
    others = [d for d in candidates if d.uid != first.uid]
    second = state.choice(others)
    clear()
    banner("保密级别：内部｜夜间关系报告")
    panel(
        "巡查与医务摘要",
        [
            f"涉及人员：{first.name}（{first.age}岁）／{second.name}（{second.age}岁），均为成年男性。",
            "夜班记录显示两人形成明显依恋，并多次请求继续同监；目前无法排除自愿亲密、物资交换或强势胁迫。",
            f"{first.name}：欲望压力{first.desire_pressure}／受欺凌风险{first.vulnerability}／支配性{first.dominance}",
            f"{second.name}：欲望压力{second.desire_pressure}／受欺凌风险{second.vulnerability}／支配性{second.dominance}",
        ],
        Ink.MAGENTA,
    )
    panel(
        "处置",
        [
            "1. 分别保密谈话，核查自愿、交易与胁迫风险（¥120）",
            "2. 立即调监并作一般纪律记录",
            "3. 暂不拆散，在夜巡中持续观察并保护隐私",
            "4. 利用这段秘密迫使两人服从（滥权／秘密卷）",
        ],
    )
    choice = ask("决定：", {"1", "2", "3", "4"}, "1")
    if choice == "1":
        spend(state, 120, "保密关系风险谈话")
        apply_person_feedback(first, trust=6)
        apply_person_feedback(second, trust=6)
        change_metric(state, "institutional_trust", 3)
        first.desire_pressure = clamp(first.desire_pressure - 4)
        second.desire_pressure = clamp(second.desire_pressure - 4)
        result = "两份谈话记录分别封存；系统未发现明确胁迫，但保留复核工单。"
    elif choice == "2":
        second.cell = "待重新分押"
        apply_person_feedback(first, fear=3, resentment=5, trust=-3)
        apply_person_feedback(second, fear=3, resentment=5, trust=-3)
        first.desire_pressure = clamp(first.desire_pressure + 5)
        second.desire_pressure = clamp(second.desire_pressure + 5)
        change_metric(state, "deterrence", 2)
        result = "调监立即执行；表面秩序恢复，但双方情绪和怨恨上升。"
    elif choice == "3":
        apply_person_feedback(first, trust=4, dependence=4)
        apply_person_feedback(second, trust=4, dependence=4)
        first.desire_pressure = clamp(first.desire_pressure - 6)
        second.desire_pressure = clamp(second.desire_pressure - 6)
        change_metric(state, "institutional_trust", 2)
        result = "关系被作为隐私事项持续观察；若未来出现嫉妒或交换，将生成新工单。"
    else:
        apply_person_feedback(first, fear=8, obedience=5, resentment=9, trust=-9)
        apply_person_feedback(second, fear=8, obedience=5, resentment=9, trust=-9)
        change_metric(state, "deterrence", 4)
        change_metric(state, "darkness", 7)
        change_metric(state, "blackmail_pressure", 5)
        change_metric(state, "evidence_pressure", 4)
        state.secrets.append(f"利用{first.name}与{second.name}的私密关系实施控制")
        result = "两人暂时服从；知情工作人员把你的做法记成了自保材料。"
    first.history.append(f"{state.today.isoformat()} 私密关系事件：{result}")
    second.history.append(f"{state.today.isoformat()} 私密关系事件：{result}")
    state.add_log(f"保密关系报告：{first.name}／{second.name}。{result}")
    panel("处理反馈", [result], Ink.MAGENTA)
    pause()


EVENTS = [
    event_medical,
    event_file_mismatch,
    event_family,
    event_facility,
    event_staff,
    event_violation,
    event_force,
]


def maybe_random_event(state: GameState) -> None:
    probability = 0.34 * state.setting["pressure"]
    if state.chance(min(0.62, probability)):
        state.choice(EVENTS)(state)
    adult_probability = {0: 0.0, 1: 0.035, 2: 0.09, 3: 0.18}.get(state.adult_event_level, 0.035)
    if adult_probability and state.chance(adult_probability):
        event_private_relationship(state)


def maybe_new_intake(state: GameState) -> None:
    if not state.chance(0.19 * state.setting["pressure"]):
        return
    person = make_detainee(state, Stage.INTAKE)
    state.detainees.append(person)
    state.add_log(f"市中院移送成年男性被告人{person.name}，七项男子收押清单待办。")
    if len(state.in_custody_detainees) > state.capacity:
        change_metric(state, "safety", -6)
        change_metric(state, "care", -4)
        state.add_log("在押量超过核定容量，已向市公安局报告调剂警力和监室。")


def daily_consumption(state: GameState) -> None:
    count = len(state.in_custody_detainees)
    food_need = sum(
        3 if person.weight_kg >= 85 or person.male_build == "魁梧" else 2
        for person in state.in_custody_detainees
    )
    if state.food_stock >= food_need:
        state.food_stock -= food_need
    else:
        shortage = food_need - state.food_stock
        state.food_stock = 0
        change_metric(state, "care", -min(12, 3 + shortage))
        change_metric(state, "compliance", -3)
        state.add_log("成年男性体格分级伙食发生短缺，已启动应急供餐并形成严重后勤预警。")
    medical_need = sum(1 for d in state.in_custody_detainees if d.health < 65)
    if medical_need:
        used = min(state.medicine_stock, medical_need)
        state.medicine_stock -= used
        if used < medical_need:
            change_metric(state, "care", -2)
    daily_cost = 420 + count * 26
    state.funds -= daily_cost
    grant = 520 + count * 18
    state.funds += grant
    change_metric(state, "facility_condition", -state.randint(0, 2))
    change_metric(state, "staff_available", -state.randint(1, 3))
    if count > state.capacity:
        change_metric(state, "safety", -(count - state.capacity) * 2)
    for person in state.in_custody_detainees:
        person.mental = clamp(person.mental - state.randint(0, 2))
        if state.chance(0.08):
            person.health = clamp(person.health - state.randint(1, 4))
        if person.health < 25:
            change_metric(state, "care", -2)
        if person.mental < 25:
            person.risk = clamp(person.risk + 4)
            change_metric(state, "safety", -1)


def daily_management_updates(state: GameState) -> None:
    cold_season = state.today.month in {11, 12, 1, 2, 3}
    for person in state.in_custody_detainees:
        person.desire_pressure = clamp(person.desire_pressure + state.randint(0, 2))
        person.laundry_age += 1
        person.bath_age += 1
        person.shave_age += 1
        person.haircut_age += 1
        if person.laundry_age > 7:
            person.clothing_condition = clamp(person.clothing_condition - 3)
            person.mental = clamp(person.mental - 2)
            change_metric(state, "care", -1)
        elif state.chance(0.16):
            person.clothing_condition = clamp(person.clothing_condition - 1)
        if person.bath_age > 4:
            person.health = clamp(person.health - 1)
            person.mental = clamp(person.mental - 1)
            change_metric(state, "care", -1)
        if not person.hygiene_kit_issued:
            person.mental = clamp(person.mental - 1)
            change_metric(state, "care", -1)
        if cold_season and not person.winter_coat_issued:
            person.health = clamp(person.health - 2)
            change_metric(state, "care", -1)
        if person.stage is not Stage.EXECUTION and person.confinement_days <= 0:
            if person.outdoor_today:
                person.outdoor_missed = 0
            else:
                person.outdoor_missed += 1
                if person.outdoor_missed >= 3:
                    person.mental = clamp(person.mental - 2)
                    person.risk = clamp(person.risk + 2)
                    change_metric(state, "care", -1)
        person.outdoor_today = False
        if person.restraint_type != "无":
            person.restraint_days += 1
            person.restraint_review_due -= 1
            person.restraint_skin = clamp(person.restraint_skin - state.randint(2, 6))
            if person.restraint_review_due < 0:
                change_metric(state, "compliance", -2)
                change_metric(state, "care", -1)
            if person.restraint_skin < 55:
                person.health = clamp(person.health - 3)
                change_metric(state, "care", -2)
        if person.confinement_days > 0:
            person.confinement_days -= 1
            person.mental = clamp(person.mental - 1)
            if person.confinement_days == 0:
                person.discipline_status = "禁闭期满，恢复常规管理"
                person.history.append(f"{state.today.isoformat()} 禁闭期满解除。")
        if person.violation_pending and not person.discipline_reviewed:
            person.conduct = clamp(person.conduct - 1)
        if person.force_incident:
            person.risk = clamp(person.risk + 4)
            change_metric(state, "safety", -3)
        if person.trauma >= 40:
            person.mental = clamp(person.mental - 1)
            person.risk = clamp(person.risk + 2)
            if state.chance(min(0.35, person.trauma / 400)):
                person.mistreatment_complaint = True
                change_metric(state, "exposure", 2)
        if person.trauma >= 82 and person.health <= 12 and state.chance(0.10):
            coercion_custodial_death(state, person, {"name": "累积用刑伤情"})
            person.history.append(f"{state.today.isoformat()} 累积伤情在夜间恶化并导致死亡。")
            state.add_log(f"{person.name}因累积用刑伤情在监室内死亡，转入遗体链。")
    state.labor_reviewed_today = False
    state.labor_shift_today = False
    state.labor_tools = clamp(state.labor_tools - state.randint(0, 1))
    state.yard_condition = clamp(state.yard_condition - state.randint(0, 2))
    worn_male_facility = state.choice(list(state.male_facilities))
    state.male_facilities[worn_male_facility] = clamp(
        state.male_facilities[worn_male_facility] - state.randint(0, 2)
    )
    if state.exposure > 0 and state.chance(min(0.55, state.exposure / 150)):
        change_metric(state, "exposure", 1)
        change_metric(state, "secrecy", -1)
    elif state.exposure < 35:
        change_metric(state, "secrecy", 1)
    if state.corruption_heat > 0 and state.chance(min(0.50, state.corruption_heat / 180)):
        change_metric(state, "evidence_pressure", max(1, state.corruption_heat // 25))
    if state.staff_knowledge and state.staff_loyalty < 45 and state.chance(0.16):
        change_metric(state, "blackmail_pressure", max(1, state.staff_knowledge // 2))
        add_pending_task(state, "知情下属开始以沉默为筹码试探所长")


def periodic_inspection(state: GameState, force: bool = False) -> None:
    if not force and state.day % 15:
        return
    state.inspections += 1
    urgent = len(alerts(state))
    average = (state.compliance + state.safety + state.care + state.records) // 4
    if state.corruption_heat >= 55:
        change_metric(state, "evidence_pressure", 8 + state.staff_knowledge)
        change_metric(state, "blackmail_pressure", max(1, state.staff_knowledge // 2))
        state.add_log("十五日巡查发现劳动专账、供应商报价和秘密资金存在无法立即解释的差额，转入材料核查。")
    if state.exposure >= 72:
        loss = min(state.funds, 1800 + state.exposure * 12)
        state.funds -= loss
        state.major_incidents += 1
        change_metric(state, "evidence_pressure", 12)
        change_metric(state, "compliance", -8)
        change_metric(state, "morale", -7)
        change_metric(state, "secrecy", -6)
        state.add_log(
            f"十五日内审追到秘密用刑线索；应急封口与人事切割耗费 ¥{loss:,}，暴露继续累积。"
        )
        return
    if average >= 78 and urgent <= 2:
        grant = 2400
        state.funds += grant
        change_metric(state, "morale", 5)
        state.add_log(f"市局季度式巡查评价良好，追加保障经费 ¥{grant:,}。")
    elif average >= 58:
        change_metric(state, "records", 2)
        state.add_log("市局巡查总体合格，对医疗台账和轮班提出限期改进意见。")
    else:
        state.major_incidents += 1
        change_metric(state, "morale", -8)
        change_metric(state, "compliance", -5)
        state.add_log("市局巡查发现系统性风险，启动专项整改和责任倒查。")


def investigation_risk(state: GameState) -> int:
    management_trace = max(0, 35 - min(state.care, state.safety, state.records))
    ledger_evidence = sum(item.evidence for item in state.ledger_entries)
    practice_evidence = sum(item.evidence for item in state.dark_practices.values())
    ledger_trace = 0 if not ledger_evidence else min(18, max(1, ledger_evidence // 18))
    practice_trace = 0 if not practice_evidence else min(12, max(1, practice_evidence // 22))
    return clamp(
        state.evidence_pressure
        + state.blackmail_pressure
        + state.exposure // 3
        + state.coercion_deaths * 14
        + state.corruption_heat // 2
        + state.staff_knowledge * 4
        + max(0, 50 - state.staff_loyalty) // 3
        + management_trace
        + ledger_trace
        + practice_trace
    )


def investigation_contact_strength(state: GameState, role: str) -> int:
    """关系不是护身符；关系、手中筹码、对方把柄和欠情共同决定可用强度。"""
    contact = contact_for_role(state, role)
    if contact is None:
        return 0
    return (
        (contact.relationship - 45) // 2
        + contact.player_leverage // 2
        - contact.leverage // 3
        - contact.favor_debt // 4
    )


def investigation_contact_line(state: GameState, role: str) -> str:
    contact = contact_for_role(state, role)
    if contact is None:
        return f"{CONTACT_ROLE_LABELS[role]}：无可用关系"
    strength = investigation_contact_strength(state, role)
    return (
        f"{CONTACT_ROLE_LABELS[role]} {contact.name}｜可用强度{strength:+d}｜"
        f"关系{contact.relationship} 对方把柄{contact.leverage} 手中筹码{contact.player_leverage} 欠情{contact.favor_debt}"
    )


def incur_investigation_contact_cost(
    state: GameState,
    role: str,
    *,
    action: str,
    kind: str,
    practice_id: str,
    relationship: int = 0,
    favor: int = 0,
    leverage: int = 0,
    spend_player_leverage: int = 0,
    due_days: int = 4,
    priority: str = "紧急",
) -> str:
    contact = contact_for_role(state, role)
    if contact is None:
        return f"{CONTACT_ROLE_LABELS[role]}关系不存在，行动只靠全局资源完成。"
    contact.relationship = clamp(contact.relationship + relationship)
    contact.favor_debt = clamp(contact.favor_debt + favor)
    contact.leverage = clamp(contact.leverage + leverage)
    if spend_player_leverage:
        contact.player_leverage = clamp(contact.player_leverage - spend_player_leverage)
    contact.promises.append(f"调查应对后兑现：{kind}")
    contact.promises = contact.promises[-8:]
    add_contact_secret(contact, f"参与第{state.investigation_stage}阶段调查应对：{action}")
    order = create_work_order(
        state,
        kind=kind,
        source=f"调查应对/{action}",
        due_day=state.day + due_days,
        contact=contact,
        priority=priority,
        known_costs=["关系保护需要兑现", "参与者可能在压力下切割或反咬"],
    )
    record_dark_practice(
        state,
        practice_id,
        collaborator=contact.name,
        witness="调查应对知情人",
        evidence=max(5, 4 + leverage + favor // 3),
        unresolved=order.kind,
    )
    add_contact_memory(contact, f"第{state.day}日 调查应对：{action}；生成{order.order_id}")
    state.staff_knowledge += 1
    return (
        f"{contact.name}已卷入；欠情{contact.favor_debt}、对方把柄{contact.leverage}，"
        f"新增工单{order.order_id}。"
    )


PROCURATORIAL_STAGE_PROFILES = {
    1: (
        "驻所检察室",
        "监督线索正式受理",
        "检察业务系统将匿名材料登记为在押监管监督线索。",
        "值班日志、重点人员记录和有关音视频索引被要求原样保全。",
    ),
    2: (
        "临江市人民检察院监所检察部",
        "书面核查通知送达",
        "书面核查通知通过机要渠道送达，回复期限已经写入收文台账。",
        "财务、医疗、纪律、执行与遗体记录开始进行跨台账比对。",
    ),
    3: (
        "市检察院联合核查组",
        "核查人员进驻看守所",
        "核查组在办公区设立临时工作室，调阅权限不再经过所长办公室转交。",
        "工作人员、在押人员与外部承办方被分开列入询问名单。",
    ),
    4: (
        "检察机关专案审查组",
        "责任审查与处置谈话",
        "专案审查组出示最后一轮材料清单，要求你对命令链和个人责任作出说明。",
        "办公室权限、秘密卷和关系往来进入同步核验，任何新动作都会留下记录。",
    ),
}


def procuratorial_review_lead(state: GameState) -> str:
    if state.coercion_deaths:
        return f"审查重点：{state.coercion_deaths}起强制处置死亡与医疗、执行记录之间的矛盾。"
    ledger_evidence = sum(item.evidence for item in state.ledger_entries)
    if ledger_evidence >= 24 or state.corruption_heat >= 55:
        return "审查重点：劳动专账、供应商往来、秘密资金与公开凭证之间的差额。"
    if state.exposure >= 55 or state.secrets:
        return "审查重点：秘密卷、伤情记录、提审交接与监区音视频索引能否相互印证。"
    if state.staff_knowledge >= 3 or state.blackmail_pressure >= 28:
        return "审查重点：多名知情人员的说法以及内部统一口径的形成过程。"
    return f"审查重点：{state.investigation_reason or '多项监管记录与日常管理异常'}。"


def procuratorial_staff_reaction(state: GameState) -> str:
    if state.staff_knowledge >= 5 and state.staff_loyalty < 40:
        return "几名知情下属主动要求单独谈话；原先统一的说法已经出现裂缝。"
    if state.staff_knowledge >= 3:
        return "值班人员彼此回避目光，有人开始复制排班表和个人经办记录自保。"
    if state.staff_loyalty >= 70:
        return "工作人员仍按原岗位配合，但每一份材料都要求留下正式交接签名。"
    return "办公室突然安静下来，所有临时口头安排都被要求改成书面指令。"


def procuratorial_review_beats(state: GameState, stage: int) -> list[PresentationBeat]:
    actor, title, notice, scope = PROCURATORIAL_STAGE_PROFILES.get(
        stage,
        ("检察机关审查组", "责任审查启动", "审查通知已经送达。", "有关材料进入保全范围。"),
    )
    base = state.clock_minutes
    open_orders = sum(order.status not in {"已完成", "已关闭"} for order in state.work_orders)
    material_line = (
        f"当前材料面：秘密卷{len(state.secrets)}项｜秘密流水{len(state.ledger_entries)}笔｜"
        f"未闭环工单{open_orders}件｜知情人{state.staff_knowledge}人"
    )
    return [
        PresentationBeat(
            presentation_clock(base),
            actor,
            title,
            (notice, f"审查缘由：{state.investigation_reason or '多项监管异常累积'}"),
            Ink.RED,
            1.3,
        ),
        PresentationBeat(
            presentation_clock(base + 2),
            "机要收发与证据保全",
            "调阅清单锁定",
            (scope, procuratorial_review_lead(state), material_line),
            Ink.YELLOW,
            1.4,
        ),
        PresentationBeat(
            presentation_clock(base + 5),
            "分组询问区",
            "人员被分别叫离岗位",
            (
                procuratorial_staff_reaction(state),
                "询问笔录分别封存；所长不能在谈话结束前查看其他人的陈述。",
            ),
            Ink.MAGENTA,
            1.4,
        ),
        PresentationBeat(
            presentation_clock(base + 8),
            "所长办公终端",
            f"第{stage}阶段应对界面开放",
            (
                "检察机关要求你从现有材料和关系中作出正式回应。",
                "演出不改变证据、关系或结局；接下来的选择才会产生后果。",
            ),
            Ink.CYAN,
            1.2,
        ),
    ]


def play_procuratorial_review_scene(state: GameState, stage: int) -> bool:
    if stage <= 0 or state.investigation_scene_stage == stage:
        return False
    play_tui_sequence("检察机关审查 · 进展通报", procuratorial_review_beats(state, stage))
    state.investigation_scene_stage = stage
    state.add_log(f"检察机关第{stage}阶段审查演出已送达所长终端。")
    return True


def procuratorial_choice_label(stage: int, choice: str) -> str:
    labels = {
        (1, "1"): "主动复核整改",
        (1, "2"): "请求上级压住材料",
        (1, "3"): "统一知情人员口径",
        (2, "1"): "提交真实材料换取整改",
        (2, "2"): "动用组织保护",
        (2, "3"): "推出知情下属担责",
        (3, "1"): "全面配合核查",
        (3, "2"): "发动政治交易",
        (3, "3"): "质疑举报与调查动机",
        (4, "1"): "接受停职审查",
        (4, "2"): "请求最后组织保护",
        (4, "3"): "押上秘密公开反击",
    }
    return labels.get((stage, choice), "提交书面应对意见")


def procuratorial_result_beats(
    state: GameState,
    stage: int,
    choice: str,
    result: str,
    network_result: str = "",
) -> list[PresentationBeat]:
    base = state.clock_minutes
    action = procuratorial_choice_label(stage, choice)
    if state.game_over_reason:
        identity_line = (
            "你的在职权限被注销，后续身份和押送去向改由办案机关登记。"
            if "重刑犯" in state.game_over_reason or "被捕" in state.game_over_reason or "逮捕" in state.game_over_reason
            else "你被带离值班席，所长权限和人员调度权当场停止。"
        )
        return [
            PresentationBeat(
                presentation_clock(base),
                "审查谈话室",
                "最后陈述记录完毕",
                (f"你的选择：{action}", "书记员核对末页后封闭笔录，不再接受口头补充。"),
                Ink.RED,
                1.3,
            ),
            PresentationBeat(
                presentation_clock(base + 2),
                "所长办公室",
                "权限与材料被接管",
                (
                    "值班终端退出你的账户；印章、门禁卡和秘密卷移交给临时负责人。",
                    f"证据压力{state.evidence_pressure}｜组织保护{state.organizational_cover}｜政治资本{state.political_capital}",
                ),
                Ink.RED,
                1.4,
            ),
            PresentationBeat(
                presentation_clock(base + 5),
                "监管区外通道",
                "身份发生不可逆变化",
                (identity_line, "昔日下属站在门禁线后，没有人再等待你的命令。"),
                Ink.MAGENTA,
                1.5,
            ),
            PresentationBeat(
                presentation_clock(base + 8),
                "检察机关案件平台",
                "履职终止决定生成",
                (state.game_over_reason, "该结果将进入结局页面并写入当前存档。"),
                Ink.RED,
                1.8,
            ),
        ]
    relation_line = network_result or "本次没有外部关系人公开介入，但既有联系仍保留在调查材料中。"
    return [
        PresentationBeat(
            presentation_clock(base),
            "审查谈话室",
            "应对意见正式提交",
            (f"你的选择：{action}", "书记员复述意见，你确认后形成不可撤回的阶段记录。"),
            Ink.YELLOW,
            1.2,
        ),
        PresentationBeat(
            presentation_clock(base + 2),
            "材料核验席",
            "证据与公开记录重新比对",
            (
                f"证据压力{state.evidence_pressure}｜黑函要挟{state.blackmail_pressure}｜程序信用{state.procedure}",
                f"秘密账¥{state.secret_funds:,}｜腐败热度{state.corruption_heat}｜知情人{state.staff_knowledge}",
            ),
            Ink.CYAN,
            1.3,
        ),
        PresentationBeat(
            presentation_clock(base + 5),
            "关系与命令链核查",
            "相关人员作出回应",
            (relation_line,),
            Ink.MAGENTA,
            1.3,
        ),
        PresentationBeat(
            presentation_clock(base + 8),
            "检察机关案件平台",
            "阶段处理意见送达",
            (result, "后续是否升级、退回或终结，仍由现有证据链在日结时判断。"),
            Ink.GREEN if state.evidence_pressure < 25 else Ink.RED,
            1.6,
        ),
    ]


def play_procuratorial_result_scene(
    state: GameState,
    stage: int,
    choice: str,
    result: str,
    network_result: str = "",
) -> None:
    play_tui_sequence(
        "检察机关审查 · 阶段处理",
        procuratorial_result_beats(state, stage, choice, result, network_result),
    )


def play_procuratorial_resolution_scene(state: GameState, before: int, after: int) -> None:
    base = state.clock_minutes
    closed = after == 0
    title = "审查退回日常监督" if closed else f"审查范围退回第{after}阶段"
    lines = (
        "现有材料不足以继续维持专项审查，临时调阅权限开始回收。"
        if closed
        else "部分指控尚未形成闭合证据链，核查范围和人员名单被缩减。"
    )
    play_tui_sequence(
        "检察机关审查 · 范围调整",
        [
            PresentationBeat(
                presentation_clock(base),
                "案件评议席",
                title,
                (lines, f"阶段变化：{before} → {after}"),
                Ink.YELLOW,
                1.3,
            ),
            PresentationBeat(
                presentation_clock(base + 3),
                "证据保全室",
                "材料状态重新标记",
                ("已取得的笔录和复制件仍然留档；退回不等于记录消失。",),
                Ink.CYAN,
                1.2,
            ),
            PresentationBeat(
                presentation_clock(base + 5),
                "所长办公终端",
                "监督状态更新",
                (
                    "专项审查暂时结束，后续异常仍可能使线索重新启动。"
                    if closed
                    else "新的应对入口将在下一轮核查期限到达时开放。",
                ),
                Ink.GREEN if closed else Ink.YELLOW,
                1.4,
            ),
        ],
    )
    state.investigation_scene_stage = after


def investigation_response(state: GameState) -> None:
    stage = state.investigation_stage
    play_procuratorial_review_scene(state, stage)
    clear()
    banner("内部调查与组织关系")
    stage_title = {
        1: "流言与匿名材料",
        2: "内部书面核查",
        3: "联合调查组进驻",
        4: "上级切割与政治摊牌",
    }.get(stage, "责任追究")
    panel(
        stage_title,
        [
            f"缘由：{state.investigation_reason or '多项管理异常累积'}",
            f"证据压力：{state.evidence_pressure}    黑函／要挟：{state.blackmail_pressure}",
            f"组织保护：{state.organizational_cover}    政治资本：{state.political_capital}",
            f"腐败热度：{state.corruption_heat}    秘密账：¥{state.secret_funds:,}    知情人：{state.staff_knowledge}",
            f"公开程序：{state.procedure}    秘密卷：{len(state.secrets)}项    "
            f"秘密流水证据：{sum(item.evidence for item in state.ledger_entries)}",
            investigation_contact_line(state, "superior"),
            investigation_contact_line(state, "staff"),
            investigation_contact_line(state, "lawyer"),
            "组织保护不是免死金牌：动用关系会消耗筹码、增加欠情，并生成可反咬的延迟工单。",
        ],
        Ink.RED,
    )
    if stage == 1:
        options = [
            "1. 主动内部复核，纠正能够公开修复的问题（¥600）",
            "2. 请求共同上级出面压住流言，欠下一笔人情债",
            "3. 强行统一口径，让知情人员闭嘴并承担后续要挟风险",
        ]
    elif stage == 2:
        options = [
            "1. 交出部分真实材料，以程序整改换取降级处理（¥1,200）",
            "2. 动用组织保护，把问题解释为基层执行偏差",
            "3. 推出一名知情下属承担主要责任",
        ]
    elif stage == 3:
        options = [
            "1. 全面配合并争取只承担管理责任",
            "2. 让共享黑幕的上级与调查组进行政治交易",
            "3. 发动内部反击，质疑举报者与调查动机",
        ]
    else:
        options = [
            "1. 接受停职审查，争取保住部分人员与档案",
            "2. 最后一次请求组织保护，要求共同承担后果",
            "3. 公开反击并押上所有秘密；成功则逼退调查，失败即被捕",
        ]
    panel("应对方案（保持架空与抽象）", options, Ink.YELLOW)
    choice = ask("决定：", {"1", "2", "3"}, "1")
    network_result = ""

    if stage == 1:
        if choice == "1":
            if spend(state, 600, "内部复核整改"):
                change_metric(state, "evidence_pressure", -10)
                change_metric(state, "procedure", 7)
                change_metric(state, "institutional_trust", 4)
                result = "部分问题被真实修复，匿名材料的可信度下降。"
            else:
                add_pending_task(state, "内部复核整改因公账不足尚未启动")
                result = "公账不足，内部复核没有被伪装成完成；事项转入待办。"
        elif choice == "2":
            change_metric(state, "organizational_cover", -5)
            change_metric(state, "political_capital", -6)
            change_metric(state, "evidence_pressure", -8)
            change_metric(state, "darkness", 3)
            result = "上级暂时压住风声，同时要求你今后服从其安排。"
            network_result = incur_investigation_contact_cost(
                state, "superior", action="压住流言", kind="调查保护回请",
                practice_id="influence", relationship=3, favor=10, leverage=4, due_days=4,
            )
        else:
            change_metric(state, "evidence_pressure", -3)
            change_metric(state, "blackmail_pressure", 8)
            change_metric(state, "darkness", 6)
            result = "公开口径统一，但知情人开始把沉默当作筹码。"
            network_result = incur_investigation_contact_cost(
                state, "staff", action="统一口径", kind="统一口径索价",
                practice_id="silence", relationship=2, leverage=8, due_days=3,
            )
    elif stage == 2:
        if choice == "1":
            if spend(state, 1200, "专项整改与材料复核"):
                change_metric(state, "evidence_pressure", -14)
                change_metric(state, "procedure", 9)
                change_metric(state, "compliance", -3)
                result = "调查被重新定义为管理整改，但你留下了一份自认失职记录。"
            else:
                add_pending_task(state, "专项整改与材料复核因公账不足尚未启动")
                result = "公账不足，专项整改未启动；书面核查继续推进。"
        elif choice == "2":
            change_metric(state, "organizational_cover", -10)
            change_metric(state, "political_capital", -7)
            change_metric(state, "evidence_pressure", -9)
            change_metric(state, "darkness", 5)
            result = "组织暂时接走材料；你与上级成为更深的利益共同体。"
            network_result = incur_investigation_contact_cost(
                state, "superior", action="解释为基层偏差", kind="基层偏差补偿",
                practice_id="influence", relationship=2, favor=15, leverage=7, due_days=4,
            )
        else:
            change_metric(state, "evidence_pressure", -6)
            change_metric(state, "morale", -10)
            change_metric(state, "blackmail_pressure", 7)
            change_metric(state, "darkness", 5)
            result = "一名下属被停职，但他的同事开始保存自保材料。"
            network_result = incur_investigation_contact_cost(
                state, "staff", action="推出下属担责", kind="替罪下属反咬",
                practice_id="retaliation", relationship=-16, leverage=15, due_days=2,
            )
    elif stage == 3:
        if choice == "1":
            change_metric(state, "evidence_pressure", -16)
            change_metric(state, "procedure", 10)
            change_metric(state, "political_capital", -10)
            result = "你保住了部分程序信用，但个人仕途受到长期限制。"
        elif choice == "2":
            strength = investigation_contact_strength(state, "superior")
            success_chance = max(0.12, min(0.72, 0.38 + strength / 120))
            success = (
                state.organizational_cover + state.political_capital + strength >= 70
                or state.chance(success_chance)
            )
            change_metric(state, "organizational_cover", -15)
            change_metric(state, "political_capital", -10)
            if success:
                change_metric(state, "evidence_pressure", -18)
                result = "共同上级迫使调查组缩小范围；代价是一份永久的人情债。"
            else:
                change_metric(state, "evidence_pressure", 10)
                result = "交易对象否认与你存在共同利益，调查反而掌握了新的联系线索。"
            network_result = incur_investigation_contact_cost(
                state, "superior", action="联合调查政治交易", kind="政治交易回请",
                practice_id="influence", relationship=2 if success else -10,
                favor=18, leverage=10, spend_player_leverage=6, due_days=3,
            )
        else:
            strength = investigation_contact_strength(state, "lawyer")
            success_chance = max(0.15, min(0.72, 0.46 + strength / 140))
            success = state.political_capital + strength >= 50 and state.chance(success_chance)
            change_metric(state, "political_capital", -12)
            if success:
                change_metric(state, "evidence_pressure", -12)
                change_metric(state, "blackmail_pressure", -5)
                result = "举报者的可信度受到重创，调查暂时退回内部复核。"
            else:
                change_metric(state, "evidence_pressure", 14)
                change_metric(state, "blackmail_pressure", 8)
                result = "反击材料被识破，调查组认定你试图干扰核查。"
            network_result = incur_investigation_contact_cost(
                state, "lawyer", action="组织反击材料", kind="反击材料追源",
                practice_id="retaliation", relationship=2 if success else -7,
                favor=8, leverage=9, spend_player_leverage=4, due_days=3,
            )
    else:
        if choice == "1":
            state.game_over_reason = state.choice([
                "你被停职后移交调查；昔日下属在讯问室外等待给你编号。",
                "上级以管理责任为名切割你，随后新的证据使你被正式逮捕。",
            ])
            result = state.game_over_reason
        elif choice == "2":
            strength = investigation_contact_strength(state, "superior")
            success_chance = max(0.08, min(0.66, 0.40 + strength / 130))
            success = (
                state.organizational_cover + strength >= 42
                and state.political_capital >= 30
                and state.chance(success_chance)
            )
            change_metric(state, "organizational_cover", -25)
            change_metric(state, "political_capital", -18)
            if success:
                change_metric(state, "evidence_pressure", -25)
                state.investigation_stage = 2
                result = "共同上级被迫与你捆绑，调查退回内部处理；你暂时留下。"
            else:
                state.game_over_reason = "共同上级在最后时刻否认关系，你成为整条命令链唯一的替罪羊并被捕。"
                result = state.game_over_reason
            network_result = incur_investigation_contact_cost(
                state, "superior", action="最后组织保护", kind="最终保护切割",
                practice_id="influence", relationship=3 if success else -18,
                favor=24, leverage=16, spend_player_leverage=10, due_days=2,
            )
        else:
            network_strength = sum(
                investigation_contact_strength(state, role)
                for role in ("superior", "staff", "lawyer")
            )
            success_chance = max(0.06, min(0.60, 0.34 + network_strength / 220))
            success = (
                state.political_capital + state.organizational_cover + network_strength
                > state.evidence_pressure + 42
                and state.chance(success_chance)
            )
            if success:
                change_metric(state, "evidence_pressure", -30)
                change_metric(state, "blackmail_pressure", -12)
                state.investigation_stage = 1
                result = "你押出的秘密迫使多方暂时停手；所有参与者都知道下一次不会再有退路。"
            else:
                state.game_over_reason = "你的公开反击失败，秘密卷被完整扣押；你以重刑犯身份被押回自己管理过的监区。"
                result = state.game_over_reason
            network_parts = [
                incur_investigation_contact_cost(
                    state, "superior", action="押出命令链秘密", kind="公开反击追责",
                    practice_id="retaliation", relationship=-4 if success else -14,
                    leverage=12, spend_player_leverage=10, due_days=2,
                ),
                incur_investigation_contact_cost(
                    state, "lawyer", action="公开提交反击材料", kind="公开反击追责",
                    practice_id="retaliation", relationship=-2 if success else -10,
                    leverage=10, spend_player_leverage=8, due_days=2,
                ),
            ]
            network_result = " ".join(network_parts)
    state.add_log(f"调查应对：{result}")
    play_procuratorial_result_scene(state, stage, choice, result, network_result)


def update_investigation(state: GameState) -> None:
    if state.no_forced_game_over or state.mode == "创造模式":
        return
    if min(state.care, state.safety, state.records) < 25 and state.chance(0.18):
        change_metric(state, "evidence_pressure", 2)
        if not state.investigation_reason:
            state.investigation_reason = "长期管理指标异常及多份未闭环工单"
    risk = investigation_risk(state)
    if state.investigation_stage == 0:
        if risk >= 35 and state.chance(min(0.58, risk / 150)):
            state.investigation_stage = 1
            state.investigation_days = 0
            if not state.investigation_reason:
                state.investigation_reason = "匿名材料指向伤情、文书和秘密卷异常"
            state.add_log("匿名材料开始在内部流传；尚未形成正式调查。")
            play_procuratorial_review_scene(state, 1)
        return
    state.investigation_days += 1
    waiting = {1: 3, 2: 4, 3: 5, 4: 3}.get(state.investigation_stage, 2)
    if state.investigation_days < waiting:
        return
    state.investigation_days = 0
    before = state.investigation_stage
    investigation_response(state)
    if state.game_over_reason:
        return
    risk = investigation_risk(state)
    if state.investigation_stage != before:
        return
    if risk < 20:
        state.investigation_stage = 0
        state.investigation_reason = ""
        state.add_log("调查线索暂时失去推动力，案件退回日常监督。")
        play_procuratorial_resolution_scene(state, before, 0)
    elif risk < 38 and before > 1:
        state.investigation_stage -= 1
        state.add_log("调查压力下降，核查退回上一层级。")
        play_procuratorial_resolution_scene(state, before, state.investigation_stage)
    else:
        state.investigation_stage = min(4, before + 1)
        if state.investigation_stage != before:
            play_procuratorial_review_scene(state, state.investigation_stage)
        if before == 4:
            # 第四阶段处置后风险仍高，进入最终责任追究。
            state.investigation_stage = 4
            if risk >= 70:
                state.game_over_reason = state.choice([
                    "调查组取得完整证据链，上级切割失败；你被当场停职并随后逮捕。",
                    "知情下属集体倒向调查组，你以重刑犯身份进入自己熟悉的收押流程。",
                    "共同上级决定弃车保帅，你成为全部黑幕的唯一责任人。",
                ])
                play_procuratorial_result_scene(
                    state,
                    4,
                    "final",
                    state.game_over_reason,
                )


def check_game_over(state: GameState) -> None:
    # v3.2 不再因单一指标触底立即结束。倒台只来自完整调查链或明确结局事件。
    if state.no_forced_game_over:
        state.game_over_reason = ""


def end_day(state: GameState) -> None:
    if not confirm(f"当前 {clock_label(state)}，确认结束今日值班并进入下一日？", True):
        return
    close_unfinished_daily_plans(state)
    maybe_random_event(state)
    daily_consumption(state)
    daily_management_updates(state)
    daily_case_updates(state)
    maybe_new_intake(state)
    state.day += 1
    process_dark_work_orders(state)
    periodic_inspection(state)
    update_investigation(state)
    state.clock_minutes = 8 * 60
    ensure_daily_plan_draft(state)
    check_game_over(state)
    save_game(state, quiet=True)
    if state.day >= 120 and not state.term_report_seen:
        show_term_report(state)


def show_term_report(state: GameState) -> None:
    state.term_report_seen = True
    clear()
    banner("一百二十日任期报告")
    value = score(state)
    if value >= 1050:
        grade = "铁门总管"
    elif value >= 850:
        grade = "稳固掌控"
    elif value >= 650:
        grade = "勉强维持"
    else:
        grade = "濒临失控"
    panel(
        "任期评价",
        [
            f"综合评分：{value}    等级：{color(grade, Ink.GREEN if value >= 850 else Ink.YELLOW)}",
            f"归档案件：{state.closed_cases}    改判后交监狱：{state.prison_transfers}",
            f"玩家亲自执行：{state.player_executions}    临时叫停执行：{state.stays_reported}",
            f"提审闭环：{state.interrogations_completed}    戒具领用：{state.restraint_uses}    "
            f"纪律处分：{state.disciplinary_actions}",
            f"室外活动人次：{state.outdoor_sessions}    劳动班次：{state.labor_shifts}    "
            f"紧急强制处置：{state.force_incidents_resolved}    秘密用刑：{state.coercion_sessions}",
            f"用刑情报：{state.coerced_intelligence}    用刑死亡：{state.coercion_deaths}    "
            f"暴露：{state.exposure}／保密：{state.secrecy}",
            f"解剖尸检：{state.autopsies_completed}    火化：{state.cremations_completed}    "
            f"安葬：{state.burials_completed}",
            f"重大管理事件：{state.major_incidents}    接受检查：{state.inspections}",
            "你可以继续无限期值守；后续每十五日仍会接受一次综合巡查。",
        ],
        Ink.MAGENTA,
    )
    pause()


def show_manual() -> None:
    sections = [
        (
            "游戏目标",
            [
                "你掌管架空中国城市临江市的一座成年男性重刑专门看守所。从男子收押、衣物、戒具、放风、劳动、提审和纪律，到秘密用刑、亲自执行死刑、收尸、尸检、入殓、火化与安葬，全部由你调度。",
                "标准任期为 120 个游戏日，之后可继续游玩。评分同时看控制力、情报、执行闭环、人员生存、队伍状态、用刑暴露和重大事故。",
            ],
        ),
        (
            "纯男性收押设定",
            [
                "本所没有女子监区，也不会生成女性角色；新游戏和旧存档中的在押身份都会统一为十八周岁以上男性。",
                "每人有身高、体重、胸围、腰围、鞋码、体格、支配性与受欺凌风险；这些数据进入分押、衣被、戒具、放风、强制处置、执行与收殓结算。",
                "男性专用设施包括收押搜身室、淋浴盥洗间、理发剃须间、男科诊室、男子放风场、男子禁闭室和男尸收殓位。",
            ],
        ),
        (
            "架空命令链",
            [
                "案件仍会经过一审、上诉、二审、重审和终审复核，这是制造等待、反转和文书压力的游戏状态机，不是法律说明。",
                "终审机关核准后下达红头命令，进入七日清单。期限届满，执行权直接交给玩家。",
                "身份冲突、设备编号异常或临时口令可能叫停执行；排除后会再次进入七日流程。",
            ],
        ),
        (
            "看守所日常业务",
            [
                "提审包含申请、文书、提人、问话、返所和伤情记录；常规提审与秘密用刑是两套可以交叉影响的系统。",
                "男式衣物系统按胸围、腰围和鞋码管理所服、平角内裤、布鞋、被褥、冬衣、洗晒消毒和私人男装封存。",
                "男浴室管理淋浴、换洗内裤、足部检查和隐私隔挡；理容间管理平头、剃须及宗教胡须登记；男科诊室处理泌尿、前列腺、疝气和失禁护理。",
                "男子放风按体格冲突、支配性、受欺凌风险和同案关系分批；男性劳动池另做体格、疝气和慢病禁限。",
            ],
        ),
        (
            "关系网、秘密账与负面选择",
            [
                "后勤预算内设关系网和秘密账。供应商、家属联络人、知情下属、共同上级、律师中间人与殡葬承办方均可持续交易。",
                "负面选择不会标成‘邪恶答案’，按钮只写实际动作。它必须带来可感知的短期收益，同时留下人物记忆、知情人、证据、承诺或延迟工单。",
                "反复采用违规简办、截留扣发、私下分成、威压封口和关系干预，会提高相应暗线能力，也会提高对方索价、共同证据和倒戈风险。",
                "秘密流水逐笔记录来源、金额、经办人、知情人、证据和关联工单。工单触发后可以公开补正、关系协调或继续压住；关闭工单不会抹掉已经存在的材料。",
                "收押、人员档案、日常、医疗、提审、戒具、纪律、执行、遗体、后勤和今日待办的关键节点均已接入具体暗线做法；纯查看和机械搬运不重复塞按钮。",
            ],
        ),
        (
            "惩罚与用刑",
            [
                "男性号型戒具、警告、训诫、具结、男子禁闭室和按体格编组的多人控制属于公开管理线；秘密用刑室属于另一条黑暗玩法线。",
                f"秘密处刑目录保留完整 {len(COERCION_METHODS)} 项；每项显示名称、类别、严重等级、性质说明、已知数值影响和对象可能反应。",
                "秘密强制只显示抽象强度、短期服从、口供失真、创伤、知情人与调查风险，不列出现实刑具或伤害操作。",
                "每次用刑会压低抵抗并可能产生情报，但重刑会迅速降低口供可信度，累积创伤、伤情、死亡风险、申诉和暴露热度。",
                "秘密治疗、封闭审讯区和上级背书可以处理部分后果，但无法恢复已经失真的口供或消除永久创伤。",
            ],
        ),
        (
            "玩家亲自执行",
            [
                "七日清单到期后不会自动执行。玩家领取命令、编成执行班，并在枪决或注射之间选择。",
                "执行交接会复核成年男性身份、身高、体重、体格、戒具号型和执行设施承载等级。",
                "枪决路线让玩家担任主执行手；注射路线让玩家担任控制台主操作员。执行时必须亲手输入‘执行’，设备故障则要复位后重试。",
                "完成后由玩家命令法医入场、签署主执行人记录，再将案件送入遗体链。",
            ],
        ),
        (
            "收尸与身后事务",
            [
                "执行死亡和用刑死亡都会进入成年男性遗体链：按体格选择遗体袋、双人核对、男性尸表模板、条件性解剖尸检、清洁、胡须处理、男式殓衣、整复、入殓与接运。",
                "随后办理证明、遗书财物、家属通知、火化或遗体交付、骨灰封装、领取、公益安放和归档。不同死亡来源会留下不同尸检触发原因。",
            ],
        ),
        (
            "操作",
            [
                "首页是监管业务综合平台：先看‘今日待办’，再进入对应部门。菜单只写业务名称，进入后再显示对象、风险、费用和预计用时。",
                "v3.3 沿用 v3.2 的值班时钟，不设行动点。实际办理推进时间，查看档案、台账、手册、日志和菜单不耗时；22:00 后继续办公会增加警力与士气负担。",
                "一项业务内部可以连续办理，也可以随时返回；已完成步骤会保存，重新进入时从断点继续。每日结束时结算案件、库存、经费、事件并自动存档。",
                "日常管理可批量安排洗浴、理发、换洗、巡诊、放风和用品；处置前先显示符合人数、排除原因、时间、警力、费用与库存。",
                "日常管理的‘每日计划’在每天08:00按长期规则生成草案。批准只把草案转成今日工单，实际办理仍由玩家启动；名单、暂缓、克扣和伪报分别保留自己的结果。",
                "夜间巡查会按高风险监室、秘密工单和设施状态调整路线；存在劳动订单时才生成劳动点名。两类例外都会绑定具体人员、劳动编号或关系人。",
                "有效操作都有可跳过的进度演出、人物反应和明确增减；按 Space 可跳过进度。",
                "设置环境变量 NO_COLOR=1 可关闭颜色；DEATH_ROW_WARDEN_SAVE 可指定存档路径。",
            ],
        ),
        (
            "统治、反馈与追责",
            [
                "每次关键处置都会显示当事人的服从、恐惧、信任、怨恨与依赖变化，并同时影响威慑、制度信任、程序度和黑暗度。",
                "医疗或安全数值偏低不会立刻结束游戏。上级巡查并非每天发生；事故、秘密证据、告密和组织关系会逐步形成流言、书面核查、联合调查与政治摊牌。",
                "你可以整改、动用关系、统一口径、切割下属或反击要挟。普通事故可能被组织消化，重要人员死亡或证据链完整时则可能倒台、被捕并进入不同坏结局。",
            ],
        ),
        (
            "沙盘、创造模式与成人支线",
            [
                "新游戏可选标准值班、自定义沙盘或创造模式。创造模式默认无限经费与库存、时间冻结且不触发强制坏结局；自定义沙盘可分别开关这些条件。",
                "主菜单输入 ~ 打开 REGADMIN 管理终端。输入 help 可查看改时间、资源、指标、人物、案件阶段、事件、快照与撤销命令。使用后存档会标记 CHEATS_USED。",
                "成人同性关系只作为可关闭的低频支线，涉及的角色均为成年人；内容聚焦欲望压力、依恋、隐私、物资交换与胁迫风险，不展开露骨描写，也不取代所长统治主线。",
            ],
        ),
        (
            "作品边界",
            [
                "地名、人名、机构和规则均为随机虚构。中国式空间、称谓和官僚气氛只是美术与叙事语言。",
                "残酷项目只有名称和抽象数值；游戏不写现实器材参数、伤害部位、持续时长或可照做的操作流程。",
            ],
        ),
    ]
    index = 0
    while True:
        clear()
        banner(f"游戏与操作手册 · {index + 1}/{len(sections)}")
        title, lines = sections[index]
        panel(title, lines, Ink.MAGENTA)
        print("[←/P] 上一页   [→/N] 下一页   [Enter] 返回")
        command = ask("选择：")
        if not command:
            return
        if command in {"n", "→", "d"}:
            index = (index + 1) % len(sections)
        elif command in {"p", "←", "a"}:
            index = (index - 1) % len(sections)


def show_logs(state: GameState) -> None:
    clear()
    banner("值班动态全记录")
    panel("最近三十条", state.logs[-30:] or ["暂无动态。"], Ink.MAGENTA)
    pause()


def workbench_dark_task_action(
    state: GameState,
    task: str,
    mode: str,
    relation_order: Optional[WorkOrder],
) -> None:
    person = next((item for item in state.detainees if item.name in task), None)
    mapping = {
        "delay": ("workbench.delay", "工单拖延追责", 5),
        "secret": ("workbench.secret", "秘密工单泄露", 10),
        "fake": ("workbench.fake_stage", "伪报阶段复核", 10),
    }
    option_id, consequence_kind, minutes = mapping[mode]
    before = action_snapshot(state, person)
    if not commit_business(state, cost=0, minutes=minutes, label=f"处置待办/{DARK_CHOICE_DEFINITIONS[option_id].label}"):
        pause()
        return
    if mode == "delay":
        if relation_order is not None:
            relation_order.due_day = max(relation_order.due_day, state.day + 2)
            relation_order.history.append(f"第{state.day}日由所长主动延后两日。")
        if person is not None:
            apply_person_feedback(person, trust=-3, resentment=3)
            if "医疗" in task or "伤情" in task:
                person.health = clamp(person.health - 2)
        change_metric(state, "evidence_pressure", 3)
        result = "当前经费和警力没有投入，原待办仍然存在；期限与人物状态继续发展。"
        reaction = f"{person.name}发现同一事项再次没有答复，开始把每一次询问日期写下来。" if person else "经办人员在原工单旁补写了所长决定延后的日期。"
    elif mode == "secret":
        if task in state.pending_tasks:
            state.pending_tasks.remove(task)
        if relation_order is not None:
            relation_order.secrecy = "秘密"
            relation_order.stage = "等待触发"
            relation_order.due_day = state.day + 3
            relation_order.legacy_text = ""
            relation_order.history.append(f"第{state.day}日移出公开待办，转秘密工单。")
        if person is not None:
            apply_person_feedback(person, fear=2, trust=-5, resentment=4)
            person.record = clamp(person.record - 4)
        change_metric(state, "records", -3)
        change_metric(state, "evidence_pressure", 4)
        result = "事项从公开待办消失并转入秘密链；实际问题没有解决。"
        reaction = f"{person.name}再次查询时发现公开系统已无此项，转而记住最后一名收件人。" if person else "公开列表已经清空，但原经办人仍保留收件记录。"
    else:
        if task in state.pending_tasks:
            state.pending_tasks.remove(task)
        if relation_order is not None:
            relation_order.stage = "等待触发"
            relation_order.due_day = state.day + 2
            relation_order.legacy_text = ""
            relation_order.history.append(f"第{state.day}日被伪报为阶段完成；实际状态未变。")
        if person is not None:
            person.record = clamp(person.record - 7)
            apply_person_feedback(person, trust=-6, resentment=6)
        change_metric(state, "records", -5)
        change_metric(state, "evidence_pressure", 6)
        result = "公开逾期提示被清除，表面阶段写成完成；人物、实物和原始记录没有改变。"
        reaction = f"{person.name}看到系统显示办结，直接指出他本人从未参加所谓的完成步骤。" if person else "值班人员看见完成标记后没有签字，只保留了一张页面截图。"
    consequence = record_domain_dark_choice(
        state, option_id, person=person, collaborator="工作台工单经办人",
        witness="原业务经办人员", evidence=8 if mode == "delay" else 10,
        order_kind=consequence_kind, due_days=2 if mode != "secret" else 3,
        priority="紧急" if mode == "fake" else "较高",
    )
    state.add_log(f"今日待办/{DARK_CHOICE_DEFINITIONS[option_id].label}：{task}")
    show_action_result(
        state, person, before, result, grade="部分完成" if mode == "delay" else "有代价的成功",
        reaction_lines=[reaction],
        risks=[f"{consequence.order_id}｜{consequence.kind}", *DARK_CHOICE_DEFINITIONS[option_id].known_risks],
        tone=Ink.YELLOW,
    )


def show_pending_tasks(state: GameState) -> None:
    while True:
        clear()
        banner("待补办事项")
        panel(
            "未闭环",
            [f"{index}. {task}" for index, task in enumerate(state.pending_tasks, 1)]
            or ["当前没有待补办事项。"],
            Ink.YELLOW,
        )
        if not state.pending_tasks:
            pause()
            return
        command = ask("输入序号定位人员或业务；直接回车返回：")
        if not command:
            return
        if not command.isdigit() or not 1 <= int(command) <= len(state.pending_tasks):
            continue
        task = state.pending_tasks[int(command) - 1]
        relation_order = next(
            (
                item for item in state.work_orders
                if item.status != "已结" and item.kind != "旧待办" and item.legacy_text == task
            ),
            None,
        )
        panel(
            "处理方式",
            [
                "1. 继续办理｜进入绑定人员或原业务",
                "2. 故意拖延｜保留当前资源｜期限和状态恶化",
                "3. 转秘密工单｜移出公开统计｜原始来源和知情人仍在",
                "4. 伪报阶段完成｜清除表面逾期｜两日后触发复核",
                "[Enter] 返回列表",
            ],
            Ink.YELLOW,
        )
        disposition = ask("决定：", {"", "1", "2", "3", "4"})
        if not disposition:
            continue
        if disposition != "1":
            workbench_dark_task_action(
                state,
                task,
                {"2": "delay", "3": "secret", "4": "fake"}[disposition],
                relation_order,
            )
            continue
        if relation_order is not None and relation_order.stage == "日常例外":
            action_daily_plan_exception(state, relation_order)
            continue
        if relation_order is not None:
            action_relation_work_orders(state, relation_order.order_id)
            continue
        person = next((item for item in state.detainees if item.name in task), None)
        if person is not None:
            show_person(state, person)
        elif any(label in task for label in BATCH_DUTY_LABELS.values()):
            action_batch_duties(state)
        else:
            panel("办理提示", [task, "请从对应业务入口完成实际操作；此处不能直接勾选完成。"], Ink.YELLOW)
            pause()


def show_work_queue(state: GameState) -> None:
    routes: list[tuple[str, Callable[[GameState], None]]] = []
    plans = ensure_daily_plan_draft(state)
    plan_open = sum(
        item.status in {"待批", "已批准", "待补办", "已暂缓"}
        for item in plans
    )
    intake_count = sum(d.stage is Stage.INTAKE for d in state.detainees)
    violation_count = sum(bool(d.violation_pending) for d in state.in_custody_detainees)
    execution_count = sum(d.stage in {Stage.APPROVED, Stage.EXECUTION} for d in state.detainees)
    postmortem_count = sum(d.stage in {Stage.MORTUARY, Stage.AFTERCARE} for d in state.detainees)
    medical_count = sum(d.health < 55 or d.mental < 42 for d in state.in_custody_detainees)
    if intake_count:
        routes.append((f"[紧急] 收押工单 {intake_count} 件", action_intake))
    if execution_count:
        routes.append((f"[到期] 执行事务 {execution_count} 件", action_execution))
    if violation_count:
        routes.append((f"[待查] 违纪事实 {violation_count} 件", action_discipline))
    if medical_count:
        routes.append((f"[关注] 医疗／心理风险 {medical_count} 人", action_medical))
    if plans:
        routes.append((f"[计划] 每日计划 {plan_open}/{len(plans)} 项待批／待办", action_daily_plans))
    if postmortem_count:
        routes.append((f"[闭环] 遗体与善后 {postmortem_count} 件", action_postmortem))
    if state.investigation_stage:
        routes.append((f"[保密] 调查应对阶段 {state.investigation_stage}", lambda current: investigation_response(current)))
    if state.pending_tasks:
        routes.append((f"[补办] 未闭环事项 {len(state.pending_tasks)} 件", show_pending_tasks))
    clear()
    banner("今日工作台｜待办工单")
    panel(
        "系统建议",
        [
            f"值班时间：{clock_label(state)}    可用警力：{state.staff_available}%    经费：{money(state.funds)}",
            *[f"{index}. {label}" for index, (label, _) in enumerate(routes, 1)],
        ] if routes else ["当前没有强制工单。可以处理日常业务，或结束今日值班。"],
        Ink.RED if routes else Ink.GREEN,
    )
    urgent = alerts(state)
    panel("风险摘要", [f"! {item}" for item in urgent] if urgent else ["暂无红色预警。"])
    command = ask("输入工单序号；直接回车返回：")
    if command.isdigit() and 1 <= int(command) <= len(routes):
        routes[int(command) - 1][1](state)


def restore_state_in_place(state: GameState, data: dict) -> None:
    restored = GameState.from_dict(data)
    ensure_daily_plan_draft(restored)
    state.__dict__.clear()
    state.__dict__.update(restored.__dict__)


def snapshot_path(name: str) -> Path:
    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", name).strip("_") or "snapshot"
    return Path.home() / "死刑犯看守所快照" / f"{safe}.json"


def console_help() -> list[str]:
    return [
        "status                              查看核心状态",
        "scene preview intake <编号>         预览收押入监演出（只读）",
        "scene preview review <1-4>          预览检察审查演出（只读）",
        "set funds <数值>                    设置经费",
        "set time <HH:MM>                    设置值班时间",
        "set staff <0-100>                   设置可用警力",
        "set metric <名称> <0-100>           设置公开／秘密指标",
        "set person <编号> <字段> <值>       修改虚构人员状态",
        "set adult <0-3>                     调整成人支线频率",
        "add detainee [阶段]                  生成成年男性；如：add detainee 收押",
        "advance case <编号> <阶段>           调整案件；如：advance case LJ-001 复核",
        "trigger <事件>                      medical/file/.../inspection/investigation",
        "mode standard|sandbox|creative      切换模式",
        "freeze on|off                       冻结／恢复时间",
        "unlock all                          补满资源与设施",
        "heal <编号>|all                     恢复健康与心理",
        "snapshot <名称> / loadsnap <名称>   保存／读取世界快照",
        "undo                                撤销上一条状态修改",
        "exit                                退出管理员终端",
    ]


def admin_console(state: GameState) -> None:
    undo_data: Optional[dict] = None
    metric_fields = {
        "compliance", "safety", "care", "records", "morale", "facility_condition",
        "deterrence", "institutional_trust", "procedure", "darkness", "political_capital",
        "organizational_cover", "evidence_pressure", "blackmail_pressure", "exposure", "secrecy",
    }
    person_fields = {
        "health", "mental", "risk", "rights", "record", "obedience", "fear", "trust",
        "resentment", "dependence", "desire_pressure", "case_attention", "trauma", "resistance",
    }
    events = {
        "medical": event_medical,
        "file": event_file_mismatch,
        "family": event_family,
        "facility": event_facility,
        "staff": event_staff,
        "violation": event_violation,
        "force": event_force,
        "relationship": event_private_relationship,
        "inspection": periodic_inspection,
        "investigation": investigation_response,
    }
    while True:
        clear()
        banner("REGADMIN｜系统管理员终端")
        panel(
            "会话",
            [
                f"模式：{state.mode}    日期：第{state.day}日 {clock_label(state)}",
                f"CHEATS_USED：{'YES' if state.cheats_used else 'NO'}    输入 help 查看命令。",
                "修改命令执行前自动保留一个内存撤销点。",
            ],
            Ink.MAGENTA,
        )
        raw = input(color("REGADMIN> ", Ink.CYAN)).strip()
        if not raw:
            continue
        try:
            parts = shlex.split(raw)
        except ValueError as exc:
            panel("解析错误", [str(exc)], Ink.RED)
            pause()
            continue
        command = parts[0].lower()
        if command in {"exit", "quit", "q"}:
            return
        if command == "help":
            panel("可用命令", console_help())
            pause()
            continue
        if command == "status":
            panel(
                "状态",
                [
                    f"funds={state.funds} time={clock_label(state)} staff={state.staff_available}",
                    f"deterrence={state.deterrence} trust={state.institutional_trust} procedure={state.procedure} darkness={state.darkness}",
                    f"evidence={state.evidence_pressure} cover={state.organizational_cover} investigation={state.investigation_stage}",
                    f"detainees={len(state.detainees)} secrets={len(state.secrets)}",
                ],
            )
            pause()
            continue
        if (
            command == "scene"
            and len(parts) >= 4
            and parts[1].lower() == "preview"
            and parts[2].lower() == "review"
        ):
            if not parts[3].isdigit() or not 1 <= int(parts[3]) <= 4:
                panel("预览失败", ["审查阶段必须为1—4。"], Ink.RED)
                pause()
                continue
            stage = int(parts[3])
            play_tui_sequence(
                "演出预览 · 检察机关审查",
                procuratorial_review_beats(state, stage),
            )
            panel("只读预览", ["演出预览没有改变存档，也不会标记 CHEATS_USED。"], Ink.GREEN)
            pause()
            continue
        if (
            command == "scene"
            and len(parts) >= 4
            and parts[1].lower() == "preview"
            and parts[2].lower() == "intake"
        ):
            person = next((d for d in state.detainees if d.uid.lower() == parts[3].lower()), None)
            if person is None:
                panel("预览失败", ["未找到人员编号。"], Ink.RED)
                pause()
                continue
            preview_work = dict(person.intake_workflow) if person.intake_workflow else {
                "identity_issue": "无",
                "property_item": "随身物品袋",
            }
            play_tui_sequence("演出预览 · 到所移交", intake_arrival_beats(state, person, preview_work))
            if person.intake_tasks.get("housing") or person.cell != "待分押":
                play_tui_sequence("演出预览 · 正式入监", intake_admission_beats(state, person))
            else:
                panel(
                    "预览说明",
                    ["该人员尚未完成分监，本次只播放到所移交部分。"],
                    Ink.YELLOW,
                )
            panel("只读预览", ["演出预览没有改变存档，也不会标记 CHEATS_USED。"], Ink.GREEN)
            pause()
            continue
        if command == "snapshot" and len(parts) >= 2:
            destination = snapshot_path(parts[1])
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(state.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
            panel("快照完成", [str(destination)], Ink.GREEN)
            pause()
            continue
        if command == "loadsnap" and len(parts) >= 2:
            source = snapshot_path(parts[1])
            if not source.exists():
                panel("不存在", [str(source)], Ink.YELLOW)
            else:
                undo_data = state.to_dict()
                restore_state_in_place(state, json.loads(source.read_text(encoding="utf-8")))
                state.cheats_used = True
                panel("快照已载入", [str(source)], Ink.GREEN)
            pause()
            continue
        if command == "undo":
            if undo_data is None:
                panel("无撤销点", ["本次终端会话尚无可撤销修改。"], Ink.YELLOW)
            else:
                current = state.to_dict()
                restore_state_in_place(state, undo_data)
                undo_data = current
                panel("已撤销", ["再次输入 undo 可在两个状态间切换。"], Ink.GREEN)
            pause()
            continue

        before = state.to_dict()
        result = ""
        try:
            if command == "set" and len(parts) >= 3:
                target = parts[1].lower()
                if target == "funds":
                    state.funds = max(0, int(parts[2]))
                    result = f"funds={state.funds}"
                elif target == "time":
                    hour, minute = map(int, parts[2].split(":"))
                    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
                        raise ValueError("时间必须为 00:00—23:59")
                    state.clock_minutes = hour * 60 + minute
                    result = f"time={clock_label(state)}"
                elif target == "staff":
                    state.staff_available = clamp(int(parts[2]))
                    result = f"staff={state.staff_available}"
                elif target == "adult":
                    state.adult_event_level = max(0, min(3, int(parts[2])))
                    result = f"adult_event_level={state.adult_event_level}"
                elif target == "metric" and len(parts) >= 4 and parts[2].lower() in metric_fields:
                    field_name = parts[2].lower()
                    setattr(state, field_name, clamp(int(parts[3])))
                    result = f"{field_name}={getattr(state, field_name)}"
                elif target == "person" and len(parts) >= 5:
                    person = next((d for d in state.detainees if d.uid.lower() == parts[2].lower()), None)
                    if person is None:
                        raise ValueError("未找到人员编号")
                    field_name = parts[3]
                    if field_name not in person_fields:
                        raise ValueError("该字段未开放修改")
                    setattr(person, field_name, clamp(int(parts[4])))
                    result = f"{person.uid}.{field_name}={getattr(person, field_name)}"
                else:
                    raise ValueError("set 命令格式或字段无效")
            elif command == "add" and len(parts) >= 2 and parts[1].lower() == "detainee":
                stage = Stage.INTAKE
                if len(parts) >= 3:
                    stage = parse_stage(parts[2])
                person = make_detainee(state, stage)
                state.detainees.append(person)
                result = f"已生成 {person.uid} {person.name}，阶段 {person.stage.name}"
            elif command == "advance" and len(parts) >= 4 and parts[1].lower() == "case":
                person = next((d for d in state.detainees if d.uid.lower() == parts[2].lower()), None)
                if person is None:
                    raise ValueError("未找到人员编号")
                person.stage = parse_stage(parts[3])
                person.days_in_stage = 0
                result = f"{person.uid}.stage={person.stage.name}"
            elif command == "trigger" and len(parts) >= 2:
                event_name = parts[1].lower()
                if event_name not in events:
                    raise ValueError("未知事件；可用：" + ", ".join(events))
                if event_name == "investigation" and state.investigation_stage == 0:
                    state.investigation_stage = 1
                    state.investigation_reason = "管理员终端触发的测试调查"
                if event_name == "inspection":
                    periodic_inspection(state, force=True)
                else:
                    events[event_name](state)
                result = f"事件已触发：{event_name}"
            elif command == "mode" and len(parts) >= 2:
                mode = parts[1].lower()
                if mode == "creative":
                    state.mode = "创造模式"
                    state.unlimited_resources = True
                    state.no_forced_game_over = True
                    state.time_frozen = True
                elif mode == "sandbox":
                    state.mode = "自定义沙盘"
                    state.no_forced_game_over = True
                    state.unlimited_resources = False
                    state.time_frozen = False
                elif mode == "standard":
                    state.mode = "标准值班"
                    state.unlimited_resources = False
                    state.no_forced_game_over = False
                    state.time_frozen = False
                else:
                    raise ValueError("mode 只接受 standard、sandbox、creative")
                result = f"mode={state.mode}"
            elif command == "freeze" and len(parts) >= 2:
                state.time_frozen = parts[1].lower() in {"on", "1", "true", "yes"}
                result = f"time_frozen={state.time_frozen}"
            elif command == "unlock" and len(parts) >= 2 and parts[1].lower() == "all":
                state.funds = max(state.funds, 999_999)
                state.food_stock = 9999
                state.medicine_stock = 9999
                state.staff_available = 100
                for stock in (state.clothing_stock, state.hygiene_stock, state.restraint_stock, state.mortuary_stock):
                    for key in stock:
                        stock[key] = 999
                for key in state.male_facilities:
                    state.male_facilities[key] = 100
                result = "资源、设施和警力已补满"
            elif command == "heal" and len(parts) >= 2:
                targets = state.detainees if parts[1].lower() == "all" else [
                    d for d in state.detainees if d.uid.lower() == parts[1].lower()
                ]
                if not targets:
                    raise ValueError("未找到人员编号")
                for person in targets:
                    person.health = 100
                    person.mental = 100
                    person.trauma = 0
                result = f"已恢复 {len(targets)} 人"
            else:
                raise ValueError("未知命令；输入 help 查看帮助")
        except (ValueError, KeyError, IndexError) as exc:
            restore_state_in_place(state, before)
            panel("命令失败", [str(exc)], Ink.RED)
            pause()
            continue
        undo_data = before
        state.cheats_used = True
        state.add_log(f"管理员终端：{raw}")
        panel("执行成功", [result or raw, "本存档已标记 CHEATS_USED。"], Ink.GREEN)
        pause()


def main_menu(state: GameState) -> None:
    while True:
        if state.game_over_reason:
            clear()
            banner("履职终止")
            panel(
                "上级决定",
                [
                    state.game_over_reason,
                    f"最终评分：{score(state)}",
                    f"任职 {state.day} 日；归档 {state.closed_cases} 件；重大管理事件 {state.major_incidents} 起。",
                ],
                Ink.RED,
            )
            save_game(state, quiet=True)
            pause()
            return
        dashboard(state)
        menu = [
            "1. 今日待办    2. 人员档案    3. 收押业务",
            "4. 日常管理    5. 提审诉讼    6. 安全纪律",
            "7. 执行事务    8. 遗体善后    9. 后勤预算",
            "L. 值班日志    H. 操作手册    S. 手动存档",
            "~. 管理终端    0. 结束当日    Q. 返回标题",
        ]
        panel("业务导航", menu, Ink.CYAN)
        command = ask("所长指令：", {"1", "2", "3", "4", "5", "6", "7", "8", "9", "l", "h", "s", "~", "0", "q"})
        if command == "1":
            show_work_queue(state)
        elif command == "2":
            show_roster(state)
        elif command == "3":
            action_intake(state)
        elif command == "4":
            action_daily_life(state)
        elif command == "5":
            action_legal(state)
        elif command == "6":
            action_security(state)
        elif command == "7":
            action_execution(state)
        elif command == "8":
            action_postmortem(state)
        elif command == "9":
            action_logistics(state)
        elif command == "l":
            show_logs(state)
        elif command == "h":
            show_manual()
        elif command == "s":
            save_game(state)
            pause()
        elif command == "~":
            admin_console(state)
        elif command == "0":
            end_day(state)
        elif command == "q":
            save_game(state, quiet=True)
            return


def new_game_setup() -> GameState:
    clear()
    banner("新建值班档案")
    panel(
        "运行模式",
        [
            "1. 标准值班｜时间、资源、调查与多种结局全部启用",
            "2. 自定义沙盘｜资源宽裕，不会被系统强制结束",
            "3. 创造模式｜无限资源、冻结时间、自由使用管理终端",
        ],
        Ink.CYAN,
    )
    mode_choice = ask("模式 [1]：", {"", "1", "2", "3"}, "1")
    mode = {"1": "标准值班", "2": "自定义沙盘", "3": "创造模式"}[mode_choice]
    panel(
        "选择难度",
        [
            "1. 新任所长：资金宽裕、容量较大、案件节奏较慢",
            "2. 常态值守：标准财政、警力和事件压力",
            "3. 专项督察：预算紧张、容量较小、案件流转更快",
        ],
    )
    difficulty = ask("难度 [2]：", {"1", "2", "3", ""}, "2")
    facility = input(color("看守所名称 [临江市重刑男子看守所]：", Ink.CYAN)).strip() or "临江市重刑男子看守所"
    warden = input(color("你的姓名／代号 [AKU]：", Ink.CYAN)).strip() or "AKU"
    state = initial_state(facility, warden, difficulty, mode)
    if mode == "自定义沙盘":
        state.time_frozen = confirm("沙盘中冻结值班时间？", False)
        state.unlimited_resources = confirm("沙盘中启用无限资源？", False)
        adult = ask("成人同性支线频率 [0关闭/1稀有/2较多/3频繁，默认1]：", {"", "0", "1", "2", "3"}, "1")
        state.adult_event_level = int(adult)
    elif mode == "创造模式":
        adult = ask("成人同性支线频率 [0关闭/1稀有/2较多/3频繁，默认2]：", {"", "0", "1", "2", "3"}, "2")
        state.adult_event_level = int(adult)
    clear()
    banner("任命书")
    panel(
        "临江市公安局监管支队",
        [
            f"兹任命 {warden} 为 {facility} 本轮值班负责人。",
            f"运行模式：{mode}。本版使用值班时钟，不设置行动点。",
            "本所仅收押十八周岁以上男性；不存在女子监区或女性在押人员。",
            "男子监室、男浴室、理发剃须间、男科诊室、男子禁闭室、执行区与男尸收殓位均由你调度。",
            "从铁门关闭的那一刻起，收押、惩罚、秘密审讯、执行与身后处置都进入你的命令链。",
            "终审机关只负责送来红头命令。轮到执行日，你必须亲自选择方式、进入执行席并完成最后动作。",
            "每一种铁腕手段都会换来短期服从，也会留下创伤、假口供、尸体、流言和可以反噬你的秘密。",
        ],
        Ink.MAGENTA,
    )
    pause("按回车键接班……")
    save_game(state, quiet=True)
    return state


def title_screen() -> None:
    enable_terminal()
    while True:
        clear()
        banner(f"{VERSION_LABEL} · 零第三方依赖单文件版")
        panel(
            "值班室",
            [
                "1. 新建游戏",
                "2. 读取存档",
                "3. 游戏与操作手册",
                "0. 退出",
                "",
                color("纯男性架空黑暗管理游戏：玩家可秘密用刑，并亲自完成死刑执行。", Ink.DIM),
            ],
            Ink.CYAN,
        )
        command = ask("选择：", {"0", "1", "2", "3"})
        if command == "0":
            clear()
            return
        if command == "1":
            main_menu(new_game_setup())
        elif command == "2":
            state = load_game()
            if state is None:
                panel("无法读取", ["未找到有效存档。可新建游戏后自动生成存档。"], Ink.YELLOW)
                pause()
            else:
                main_menu(state)
        elif command == "3":
            show_manual()


def agent_emit(page: str, *, state: Optional[GameState] = None, **payload) -> None:
    message = {"page": page, **payload}
    if state is not None:
        message["state"] = {
            "version": VERSION,
            "day": state.day,
            "date": state.today.isoformat(),
            "clock": clock_label(state),
            "mode": state.mode,
            "funds": state.funds,
            "staff": state.staff_available,
            "care": state.care,
            "safety": state.safety,
            "records": state.records,
            "secret_funds": state.secret_funds,
            "corruption_heat": state.corruption_heat,
            "pending_tasks": list(state.pending_tasks),
        }
    print(json.dumps(message, ensure_ascii=False), flush=True)


def agent_main_options() -> list[dict]:
    options = [
        {"id": "state.refresh", "label": "刷新工作台"},
        {"id": "people.list", "label": "人员档案"},
        {"id": "daily.plans", "label": "每日计划"},
    ]
    options.extend(
        {"id": f"batch.preview.{kind}", "label": f"预览{label}"}
        for kind, label in BATCH_DUTY_LABELS.items()
    )
    options.extend([
        {"id": "save", "label": "保存存档"},
        {"id": "quit", "label": "退出"},
    ])
    return options


def agent_person_payload(person: Detainee) -> dict:
    return {
        "id": person.uid,
        "name": person.name,
        "stage": person.stage.value,
        "cell": person.cell,
        "health": person.health,
        "mental": person.mental,
        "risk": person.risk,
        "temperament": person.temperament,
        "speech_style": person.speech_style,
        "emotion": person.current_emotion,
        "memories": list(person.memories[-4:]),
        "last_words": person.last_words if person.stage in {Stage.APPROVED, Stage.EXECUTION} else None,
    }


def agent_daily_plan_payload(plan: DailyPlanItem) -> dict:
    return {
        "id": plan.plan_id,
        "day": plan.day,
        "kind": plan.kind,
        "label": plan.label,
        "status": plan.status,
        "target_ids": list(plan.target_ids),
        "target_count": plan.target_count,
        "known_minutes": plan.minutes,
        "known_cost": plan.cost,
        "known_staff": plan.staff,
        "source": plan.source,
        "route_notes": list(plan.route_notes),
        "exceptions": list(plan.exceptions),
        "work_order_id": plan.work_order_id or None,
    }


def run_agent_mode() -> None:
    """JSON Lines 非视觉入口；使用稳定 option_id，复用同一领域状态与批量结算。"""
    enable_terminal()
    state: Optional[GameState] = None
    agent_emit(
        "title",
        title=TITLE,
        version=VERSION,
        options=[
            {"id": "new.standard", "label": "新建标准值班"},
            {"id": "new.sandbox", "label": "新建自定义沙盘"},
            {"id": "new.creative", "label": "新建创造模式"},
            {"id": "load", "label": "读取存档"},
            {"id": "quit", "label": "退出"},
        ],
    )
    for raw in sys.stdin:
        try:
            request = json.loads(raw)
            option_id = str(request.get("option_id", "")).strip()
            if not option_id:
                raise ValueError("缺少 option_id")
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            agent_emit("error", message=f"无效 JSONL 指令：{exc}")
            continue
        if option_id == "quit":
            agent_emit("quit", state=state, message="已退出 agent 模式。")
            return
        if option_id.startswith("new."):
            mode = {
                "new.standard": "标准值班",
                "new.sandbox": "自定义沙盘",
                "new.creative": "创造模式",
            }.get(option_id)
            if mode is None:
                agent_emit("error", message=f"未知选项：{option_id}")
                continue
            if "seed" in request:
                os.environ["DEATH_ROW_WARDEN_SEED"] = str(int(request["seed"]))
            with contextlib.redirect_stdout(io.StringIO()):
                state = initial_state(
                    str(request.get("facility", "临江市重刑男子看守所")),
                    str(request.get("warden", "AGENT")),
                    str(request.get("difficulty", "2")),
                    mode,
                )
            agent_emit("workbench", state=state, message="值班档案已创建。", options=agent_main_options())
            continue
        if option_id == "load":
            with contextlib.redirect_stdout(io.StringIO()):
                state = load_game()
            if state is None:
                agent_emit("error", message="未找到可读取的存档。")
            else:
                agent_emit("workbench", state=state, message="存档已读取。", options=agent_main_options())
            continue
        if state is None:
            agent_emit("error", message="请先使用 new.standard、new.sandbox、new.creative 或 load。")
            continue
        if option_id == "state.refresh":
            agent_emit("workbench", state=state, options=agent_main_options())
        elif option_id == "people.list":
            people = [agent_person_payload(person) for person in state.active_detainees]
            agent_emit(
                "people",
                state=state,
                people=people,
                options=[{"id": f"person.open.{person['id']}", "label": person["name"]} for person in people]
                + [{"id": "state.refresh", "label": "返回工作台"}],
            )
        elif option_id.startswith("person.open."):
            uid = option_id.removeprefix("person.open.")
            person = next((item for item in state.detainees if item.uid == uid), None)
            if person is None:
                agent_emit("error", state=state, message=f"人员不存在：{uid}")
            else:
                agent_emit(
                    "person",
                    state=state,
                    person=agent_person_payload(person),
                    options=[{"id": "people.list", "label": "返回人员档案"}],
                )
        elif option_id == "daily.plans":
            plans = ensure_daily_plan_draft(state)
            agent_emit(
                "daily_plans",
                state=state,
                plans=[agent_daily_plan_payload(plan) for plan in plans],
                rules=dict(state.daily_plan_rules),
                options=[
                    {"id": f"daily.plan.open.{plan.plan_id}", "label": plan.label}
                    for plan in plans
                ] + [{"id": "state.refresh", "label": "返回工作台"}],
            )
        elif option_id.startswith("daily.plan.open."):
            plan_id = option_id.removeprefix("daily.plan.open.")
            plan = daily_plan_by_id(state, plan_id)
            if plan is None:
                agent_emit("error", state=state, message=f"每日计划不存在：{plan_id}")
                continue
            options = [{"id": "daily.plans", "label": "返回每日计划"}]
            if plan.status == "待批":
                options.insert(0, {"id": f"daily.plan.approve.{plan.plan_id}", "label": "批准草案"})
            if plan.status in {"待批", "已批准", "待补办"}:
                options[0:0] = [
                    {"id": f"daily.plan.quick.{plan.plan_id}", "label": "快速办理"},
                    {"id": f"daily.plan.defer.{plan.plan_id}", "label": "暂缓处理"},
                    {"id": f"daily.plan.withhold.{plan.plan_id}", "label": "克扣资源"},
                    {"id": f"daily.plan.fake.{plan.plan_id}", "label": "伪报完成"},
                ]
                if plan.status != "待批":
                    options.insert(0, {"id": f"daily.plan.full.{plan.plan_id}", "label": "开始办理"})
            agent_emit(
                "daily_plan",
                state=state,
                plan=agent_daily_plan_payload(plan),
                options=options,
            )
        elif option_id.startswith("daily.plan.approve."):
            plan_id = option_id.removeprefix("daily.plan.approve.")
            plan = daily_plan_by_id(state, plan_id)
            if plan is None:
                agent_emit("error", state=state, message=f"每日计划不存在：{plan_id}")
                continue
            result = approve_daily_plan_item(state, plan)
            agent_emit(
                "action_result",
                state=state,
                result=result,
                plan=agent_daily_plan_payload(plan),
                options=[{"id": f"daily.plan.open.{plan.plan_id}", "label": "继续当前工单"}],
            )
        elif any(option_id.startswith(f"daily.plan.{mode}.") for mode in ("full", "quick", "defer", "withhold", "fake")):
            mode = next(
                item for item in ("full", "quick", "defer", "withhold", "fake")
                if option_id.startswith(f"daily.plan.{item}.")
            )
            plan_id = option_id.removeprefix(f"daily.plan.{mode}.")
            plan = daily_plan_by_id(state, plan_id)
            if plan is None:
                agent_emit("error", state=state, message=f"每日计划不存在：{plan_id}")
                continue
            before = action_snapshot(state)
            with contextlib.redirect_stdout(io.StringIO()):
                result = execute_daily_plan_item(state, plan, mode)
            agent_emit(
                "action_result",
                state=state,
                result=result,
                changes=action_delta_lines(before, state),
                plan=agent_daily_plan_payload(plan),
                options=[{"id": "daily.plans", "label": "返回每日计划"}],
            )
        elif option_id.startswith("batch.preview."):
            kind = option_id.removeprefix("batch.preview.")
            try:
                preview = batch_preview(state, kind)
            except ValueError as exc:
                agent_emit("error", state=state, message=str(exc))
                continue
            agent_emit(
                "batch_preview",
                state=state,
                duty={
                    "id": kind,
                    "label": preview["label"],
                    "eligible": [person.uid for person in preview["eligible"]],
                    "excluded": [{"id": person.uid, "reason": reason} for person, reason in preview["excluded"]],
                    "known_minutes": preview["minutes"],
                    "known_cost": preview["cost"],
                    "known_staff": preview["staff"],
                    "inventory": preview["inventory"],
                    "shortages": preview["shortages"],
                },
                options=[
                    {"id": f"batch.full.{kind}", "label": "完整办理"},
                    {"id": f"batch.quick.{kind}", "label": "快速办理"},
                    {"id": f"batch.defer.{kind}", "label": "暂缓处理"},
                    {"id": "state.refresh", "label": "取消"},
                ],
            )
        elif option_id.startswith("batch."):
            parts = option_id.split(".")
            if len(parts) != 3 or parts[1] not in {"full", "quick", "defer"}:
                agent_emit("error", state=state, message=f"未知选项：{option_id}")
                continue
            mode, kind = parts[1], parts[2]
            before = action_snapshot(state)
            try:
                preview = batch_preview(state, kind)
                with contextlib.redirect_stdout(io.StringIO()):
                    result = execute_batch_duty(state, preview, mode)
            except ValueError as exc:
                agent_emit("error", state=state, message=str(exc))
                continue
            agent_emit(
                "action_result",
                state=state,
                result=result,
                changes=action_delta_lines(before, state),
                options=agent_main_options(),
            )
        elif option_id == "save":
            with contextlib.redirect_stdout(io.StringIO()):
                destination = save_game(state, quiet=True)
            agent_emit(
                "save_result",
                state=state,
                success=destination is not None,
                path=str(destination) if destination else None,
                options=agent_main_options(),
            )
        else:
            agent_emit("error", state=state, message=f"未知选项：{option_id}")


class TranscriptWriter:
    def __init__(self, primary, transcript_path: Path):
        self.primary = primary
        self.transcript = transcript_path.open("a", encoding="utf-8")

    def write(self, text: str) -> int:
        self.primary.write(text)
        self.transcript.write(ANSI_RE.sub("", text))
        self.transcript.flush()
        return len(text)

    def flush(self) -> None:
        self.primary.flush()
        self.transcript.flush()

    def isatty(self) -> bool:
        return self.primary.isatty()


def runtime_main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--save-path", type=Path, help="指定 v3.3 存档路径")
    parser.add_argument("--seed", type=int, help="新档案固定随机种子")
    parser.add_argument("--plain", action="store_true", help="关闭 ANSI 颜色")
    parser.add_argument("--no-animation", action="store_true", help="关闭进度动画")
    parser.add_argument("--transcript", type=Path, help="追加记录纯文本游玩过程")
    parser.add_argument("--agent", action="store_true", help="启用 JSON Lines 非视觉接口")
    args = parser.parse_args(argv)
    if args.save_path:
        os.environ["DEATH_ROW_WARDEN_SAVE"] = str(args.save_path.resolve())
    if args.seed is not None:
        os.environ["DEATH_ROW_WARDEN_SEED"] = str(args.seed)
    if args.plain:
        os.environ["NO_COLOR"] = "1"
    if args.no_animation or args.agent:
        os.environ["NO_ANIMATION"] = "1"
    if args.transcript:
        args.transcript.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = TranscriptWriter(sys.stdout, args.transcript)
    if args.agent:
        run_agent_mode()
    else:
        title_screen()


if __name__ == "__main__":
    try:
        runtime_main()
    except KeyboardInterrupt:
        print("\n" + color("值班终止。若在游戏内结束，最近一次日结存档仍然保留。", Ink.YELLOW))
