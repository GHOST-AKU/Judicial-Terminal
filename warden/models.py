from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Memory:
    day: int
    category: str
    text: str
    valence: int = 0
    secret: bool = False


@dataclass
class Detainee:
    id: str
    name: str
    age: int
    case: str
    stage: str = "在押"
    cell: str = "待分监"
    health: int = 70
    mental: int = 60
    trust: int = 35
    obedience: int = 45
    fear: int = 35
    resentment: int = 15
    dignity: int = 55
    honesty: int = 50
    talkative: int = 50
    sensitivity: int = 50
    attachment: int = 40
    dominance: int = 40
    desire_pressure: int = 30
    intimate_boundary: str = "未评估"
    voice: str = "谨慎"
    traits: List[str] = field(default_factory=list)
    hidden_intent: str = "观察"
    last_words: str = ""
    alive: bool = True
    admitted: bool = True
    needs_intake: bool = False
    violation_open: bool = False
    execution_due: bool = False
    labor_eligible: bool = True
    bath_age: int = 0
    haircut_age: int = 0
    laundry_age: int = 0
    restraint: str = "无"
    restraint_reason: str = ""
    restraint_approved: bool = False
    restraint_fit: str = "待检查"
    restraint_review_day: int = 0
    restraint_skin: int = 100
    restraint_logs: List[str] = field(default_factory=list)
    lawyer_status: str = "待确认"
    family_status: str = "待联系"
    appeal_status: str = "无待办"
    petition_count: int = 0
    interrogation_count: int = 0
    confession_reliability: int = 60
    injury_evidence: int = 0
    property_status: str = "在库"
    remains_status: str = "无"
    family_response: str = ""
    story_stage: int = 0
    promises: Dict[str, bool] = field(default_factory=dict)
    relationships: Dict[str, int] = field(default_factory=dict)
    inventory: Dict[str, int] = field(default_factory=lambda: {"衣物": 1, "用品": 1})
    memories: List[Memory] = field(default_factory=list)
    flags: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkStep:
    id: str
    label: str
    state: str = "pending"
    note: str = ""


@dataclass
class WorkOrder:
    id: str
    kind: str
    title: str
    subject_ids: List[str]
    priority: str = "普通"
    due_day: int = 0
    secrecy: str = "公开"
    status: str = "open"
    steps: List[WorkStep] = field(default_factory=list)
    current_step: int = 0
    context: Dict[str, Any] = field(default_factory=dict)
    history: List[str] = field(default_factory=list)
    blocked_reason: str = ""

    @property
    def progress(self) -> str:
        done = sum(1 for item in self.steps if item.state == "done")
        return f"{done}/{len(self.steps)}"

    @property
    def complete(self) -> bool:
        return self.status == "complete"


@dataclass
class StaffMember:
    id: str
    name: str
    role: str
    skill: int = 55
    morale: int = 55
    loyalty: int = 45
    greed: int = 35
    knowledge: int = 0
    complicity: int = 0
    resentment: int = 0
    blackmail: int = 0
    status: str = "在岗"
    memories: List[str] = field(default_factory=list)


@dataclass
class ExternalActor:
    id: str
    name: str
    role: str
    influence: int = 40
    trust: int = 35
    greed: int = 45
    leverage: int = 0
    relationship: int = 0
    active: bool = True
    secrets: List[str] = field(default_factory=list)


@dataclass
class CaseRecord:
    id: str
    detainee_id: str
    status: str = "在办"
    attention: int = 10
    evidence: int = 50
    contradictions: List[str] = field(default_factory=list)
    lawyer_requests: int = 0
    family_requests: int = 0
    petitions: int = 0
    review_flags: List[str] = field(default_factory=list)
    history: List[str] = field(default_factory=list)


@dataclass
class Investigation:
    id: str
    title: str
    level: str = "内部核查"
    stage: str = "材料受理"
    heat: int = 20
    evidence: int = 10
    witness_pressure: int = 0
    deadline_day: int = 0
    allegations: List[str] = field(default_factory=list)
    witnesses: List[str] = field(default_factory=list)
    responses: List[str] = field(default_factory=list)
    outcome: str = "进行中"


@dataclass
class Effect:
    target: str
    amount: int
    subject: str = "state"
    label: str = ""


@dataclass
class ChoiceDefinition:
    id: str
    label: str
    known: str
    minutes: int = 0
    cost: int = 0
    staff: int = 0
    effects: List[Effect] = field(default_factory=list)
    risk: int = 0
    risk_kind: str = ""
    route_tags: Dict[str, int] = field(default_factory=dict)
    memory: str = ""
    dialogue_tone: str = ""
    requires: Dict[str, Any] = field(default_factory=dict)
    schema_version: str = "3.5.1"


@dataclass
class Delta:
    label: str
    before: int
    amount: int
    after: int


@dataclass
class ActionResult:
    grade: str
    summary: str
    scenes: List[str] = field(default_factory=list)
    dialogue: List[str] = field(default_factory=list)
    deltas: List[Delta] = field(default_factory=list)
    discoveries: List[str] = field(default_factory=list)
    delayed_risks: List[str] = field(default_factory=list)
    new_orders: List[str] = field(default_factory=list)
    next_hint: str = ""
    state_changes: List[str] = field(default_factory=list)
    schema_version: str = "3.5.1"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GameState:
    version: str = "3.5"
    seed: int = 3301
    day: int = 1
    minute: int = 8 * 60
    legal_funds: int = 18000
    labor_account: int = 0
    secret_funds: int = 0
    staff_total: int = 12
    staff_available: int = 10
    facility_condition: int = 72
    medical_capacity: int = 2
    bath_capacity: int = 4
    yard_capacity: int = 8
    workshop_capacity: int = 6
    procedure: int = 55
    care: int = 45
    safety: int = 60
    deterrence: int = 45
    morale: int = 55
    loyalty: int = 45
    staff_knowledge: int = 0
    corruption_heat: int = 0
    evidence_pressure: int = 0
    blackmail_pressure: int = 0
    organizational_cover: int = 10
    political_capital: int = 15
    route_scores: Dict[str, int] = field(default_factory=lambda: {
        "照顾": 0, "程序": 0, "效率": 0, "铁腕": 0, "腐败": 0, "黑暗": 0
    })
    stock: Dict[str, int] = field(default_factory=lambda: {
        "洗浴用品": 24, "衣物": 18, "医疗包": 10, "生产工具": 12, "戒具组件": 8
    })
    detainees: Dict[str, Detainee] = field(default_factory=dict)
    staff: Dict[str, StaffMember] = field(default_factory=dict)
    actors: Dict[str, ExternalActor] = field(default_factory=dict)
    case_records: Dict[str, CaseRecord] = field(default_factory=dict)
    investigations: Dict[str, Investigation] = field(default_factory=dict)
    work_orders: Dict[str, WorkOrder] = field(default_factory=dict)
    delayed_events: List[Dict[str, Any]] = field(default_factory=list)
    logs: List[str] = field(default_factory=list)
    standing_orders: Dict[str, bool] = field(default_factory=dict)
    secrets: List[str] = field(default_factory=list)
    story_flags: Dict[str, bool] = field(default_factory=dict)
    endings_unlocked: List[str] = field(default_factory=list)
    game_over: bool = False
    ending_id: str = ""
    creative_mode: bool = False
    cheats_used: bool = False
    counters: Dict[str, int] = field(default_factory=lambda: {"work_order": 1000, "investigation": 0})

    @property
    def clock(self) -> str:
        return f"第{self.day}日 {self.minute // 60:02d}:{self.minute % 60:02d}"

    @property
    def route(self) -> str:
        best = max(self.route_scores.values()) if self.route_scores else 0
        if best < 8:
            return "尚未定型"
        winners = [key for key, value in self.route_scores.items() if value == best]
        return "／".join(winners)

    def next_order_id(self, prefix: str = "WO") -> str:
        self.counters["work_order"] = self.counters.get("work_order", 1000) + 1
        return f"{prefix}-{self.counters['work_order']}"

    def next_investigation_id(self) -> str:
        self.counters["investigation"] = self.counters.get("investigation", 0) + 1
        return f"DC-{self.counters['investigation']:03d}"

    def add_time(self, minutes: int) -> None:
        self.minute += max(0, minutes)
        while self.minute >= 24 * 60:
            self.minute -= 24 * 60
            self.day += 1
            for person in self.detainees.values():
                if person.alive:
                    person.bath_age += 1
                    person.haircut_age += 1
                    person.laundry_age += 1
                    person.desire_pressure = min(100, person.desire_pressure + 2)
