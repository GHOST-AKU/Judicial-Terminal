from __future__ import annotations

import json
import os
import random
import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .content import create_order, initial_state
from .models import (CaseRecord, Detainee, ExternalActor, GameState,
                     Investigation, Memory, StaffMember, WorkOrder, WorkStep)


class SaveError(RuntimeError):
    pass


def state_to_dict(state: GameState) -> Dict[str, Any]:
    return asdict(state)


def _memory(raw: Dict[str, Any]) -> Memory:
    return Memory(**{key: raw[key] for key in ("day", "category", "text", "valence", "secret") if key in raw})


def _detainee(raw: Dict[str, Any]) -> Detainee:
    allowed = set(Detainee.__dataclass_fields__)
    values = {key: value for key, value in raw.items() if key in allowed and key != "memories"}
    values["memories"] = [_memory(item) for item in raw.get("memories", [])]
    return Detainee(**values)


def _step(raw: Dict[str, Any]) -> WorkStep:
    return WorkStep(**{key: raw[key] for key in ("id", "label", "state", "note") if key in raw})


def _order(raw: Dict[str, Any]) -> WorkOrder:
    allowed = set(WorkOrder.__dataclass_fields__)
    values = {key: value for key, value in raw.items() if key in allowed and key != "steps"}
    values["steps"] = [_step(item) for item in raw.get("steps", [])]
    return WorkOrder(**values)


def _plain_dataclass(cls, raw: Dict[str, Any]):
    allowed = set(cls.__dataclass_fields__)
    return cls(**{key: value for key, value in raw.items() if key in allowed})


def state_from_dict(raw: Dict[str, Any]) -> GameState:
    source_version = str(raw.get("version"))
    if source_version not in {"3.3", "3.4", "3.5"}:
        raise SaveError("不是可读取的 v3.3-v3.5 存档")
    allowed = set(GameState.__dataclass_fields__)
    values = {key: value for key, value in raw.items()
              if key in allowed and key not in {"detainees", "staff", "actors", "case_records", "investigations", "work_orders"}}
    values["version"] = "3.5"
    state = GameState(**values)
    state.detainees = {key: _detainee(value) for key, value in raw.get("detainees", {}).items()}
    state.staff = {key: _plain_dataclass(StaffMember, value) for key, value in raw.get("staff", {}).items()}
    state.actors = {key: _plain_dataclass(ExternalActor, value) for key, value in raw.get("actors", {}).items()}
    state.case_records = {key: _plain_dataclass(CaseRecord, value) for key, value in raw.get("case_records", {}).items()}
    state.investigations = {key: _plain_dataclass(Investigation, value) for key, value in raw.get("investigations", {}).items()}
    state.work_orders = {key: _order(value) for key, value in raw.get("work_orders", {}).items()}
    from .advanced_engine import ensure_advanced_state
    ensure_advanced_state(state)
    return state


def save_state(state: GameState, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(state_to_dict(state), ensure_ascii=False, indent=2)
    temp.write_text(payload, encoding="utf-8")
    # 写回前先验证临时文件，避免半成品覆盖有效存档。
    check = json.loads(temp.read_text(encoding="utf-8"))
    state_from_dict(check)
    os.replace(str(temp), str(path))


def _old_people(raw: Dict[str, Any]):
    people = raw.get("detainees", [])
    if isinstance(people, dict):
        return list(people.values())
    return people if isinstance(people, list) else []


def _migrate_person(item: Dict[str, Any], index: int, rng: random.Random) -> Detainee:
    person_id = str(item.get("uid") or item.get("id") or f"MIG-{index + 1:04d}")
    executed = bool(item.get("executed") or item.get("death_verified"))
    voices = ["强硬", "谨慎", "讨好", "沉默", "讥讽"]
    traits = [["要面子", "谨慎"], ["敏感", "依恋"], ["争强", "记仇"], ["沉默", "观察"]]
    return Detainee(
        id=person_id,
        name=str(item.get("name", f"迁移人员{index + 1}")),
        age=int(item.get("age", 30)),
        case=str(item.get("charge") or item.get("case") or "旧案待复核"),
        stage="遗体待办" if executed else str(item.get("stage", "在押")),
        cell=str(item.get("cell", "待复核")),
        health=int(item.get("health", 70)), mental=int(item.get("mental", 60)),
        trust=int(item.get("trust", 35)), obedience=int(item.get("obedience", 45)),
        fear=int(item.get("fear", 35)), resentment=int(item.get("resentment", 15)),
        dignity=max(0, min(100, int(item.get("rights", rng.randint(40, 75))))),
        honesty=max(0, min(100, int(item.get("confession_reliability", rng.randint(35, 75))))),
        talkative=rng.randint(25, 80), sensitivity=int(item.get("vulnerability", rng.randint(30, 80))),
        attachment=int(item.get("dependence", rng.randint(20, 65))),
        dominance=int(item.get("dominance", rng.randint(25, 75))), voice=rng.choice(voices),
        desire_pressure=int(item.get("desire_pressure", rng.randint(20, 60))),
        traits=rng.choice(traits), hidden_intent="由旧档案生成，待复核",
        last_words=str(item.get("last_words", "旧存档没有完整遗言记录。")),
        alive=not executed, admitted=all(bool(v) for v in item.get("intake_tasks", {}).values()) if item.get("intake_tasks") else True,
        needs_intake=not all(bool(v) for v in item.get("intake_tasks", {}).values()) if item.get("intake_tasks") else False,
        violation_open=bool(item.get("violation_pending")),
        execution_due=bool(item.get("execution_started")) and not executed,
        labor_eligible=not executed and not bool(item.get("labor_prohibition_recorded")),
        bath_age=max(0, int(item.get("bath_age", 0))), haircut_age=max(0, int(item.get("haircut_age", 0))),
        laundry_age=max(0, int(item.get("laundry_age", 0))),
        restraint=str(item.get("restraint_type", "无")),
        memories=[Memory(1, "migration", text, 0) for text in item.get("history", [])[-8:]],
        flags={"v3.2_uid": person_id, "migration_review": True,
               "old_intake_tasks": item.get("intake_tasks", {}),
               "old_execution_tasks": item.get("execution_tasks", {}),
               "old_exec_tasks": item.get("exec_tasks", {}),
               "old_mortuary_tasks": item.get("mortuary_tasks", {})},
    )


def migrate_v32(raw: Dict[str, Any], seed: int) -> GameState:
    migration_seed = int(raw.get("seed", seed))
    rng = random.Random(migration_seed)
    state = GameState(seed=migration_seed)
    state.day = max(1, int(raw.get("day", 1)))
    state.minute = int(raw.get("clock_minutes", raw.get("minute", 8 * 60)))
    state.legal_funds = max(0, int(raw.get("funds", 18000)))
    state.labor_account = max(0, int(raw.get("labor_fund", 0)))
    state.secret_funds = max(0, int(raw.get("black_fund", raw.get("secret_funds", 0))))
    state.staff_available = max(0, int(raw.get("staff_available", 10)))
    state.staff_total = max(state.staff_available, 12)
    for name, old_name, default in (
        ("procedure", "procedure", 55), ("care", "care", 45), ("safety", "safety", 60),
        ("deterrence", "deterrence", 45), ("morale", "morale", 55),
        ("evidence_pressure", "evidence_pressure", 0),
        ("organizational_cover", "organizational_cover", 10),
        ("political_capital", "political_capital", 15),
    ):
        setattr(state, name, max(0, min(100, int(raw.get(old_name, default)))))
    darkness = max(0, int(raw.get("darkness", 0)))
    state.route_scores["黑暗"] = darkness // 8
    state.route_scores["程序"] = state.procedure // 15
    state.stock.update({
        "洗浴用品": max(0, int(raw.get("hygiene_stock", 24))),
        "衣物": max(0, int(raw.get("clothing_stock", 18))),
        "医疗包": max(0, int(raw.get("medicine_stock", 10))),
        "生产工具": max(0, int(raw.get("labor_tools", 12))),
    })
    for index, item in enumerate(_old_people(raw)):
        if isinstance(item, dict):
            person = _migrate_person(item, index, rng)
            state.detainees[person.id] = person
    if not state.detainees:
        raise SaveError("旧存档中没有可迁移的人员；迁移停止，原文件未改动。")

    # 旧清单只转换可判断状态；不能判断的内容进入明确的待复核工单。
    for person in state.detainees.values():
        if person.needs_intake:
            intake = create_order(state, "intake", [person.id], "迁移：继续收押")
            old_steps = person.flags.get("old_intake_tasks", {})
            mapping = {"identity": "identity", "medical": "injury", "property": "property",
                       "clothing": "grooming", "grooming": "grooming", "rights": "rights", "housing": "housing"}
            for old_key, new_key in mapping.items():
                if old_steps.get(old_key):
                    for step in intake.steps:
                        if step.id == new_key:
                            step.state, step.note = "done", "由v3.2清单迁移"
            intake.current_step = next((index for index, step in enumerate(intake.steps) if step.state != "done"), len(intake.steps))
            if intake.current_step >= len(intake.steps):
                intake.status = "complete"
        if person.violation_open:
            create_order(state, "discipline", [person.id], "迁移：违纪待复核")
        if person.execution_due:
            execution = create_order(state, "execution", [person.id], "迁移：执行进度待复核")
            old_execution = person.flags.get("old_execution_tasks", {})
            old_preparation = person.flags.get("old_exec_tasks", {})
            completed = {
                "order": bool(old_preparation.get("order")),
                "team": bool(old_execution.get("team")),
                "identity": bool(old_execution.get("identity") or old_preparation.get("identity")),
                "last_words": bool(old_preparation.get("meeting") or old_preparation.get("letters")),
                "position": bool(old_execution.get("site") or old_execution.get("handover")),
                "progress": bool(old_execution.get("execute")),
                "confirmation": bool(old_execution.get("death")),
            }
            for step in execution.steps:
                if completed.get(step.id):
                    step.state, step.note = "done", "由v3.2清单迁移"
            execution.current_step = next((index for index, step in enumerate(execution.steps) if step.state != "done"), len(execution.steps))
            if execution.current_step >= len(execution.steps):
                execution.status = "complete"
        if any(bool(value) for value in person.flags.get("old_mortuary_tasks", {}).values()):
            remains_id = state.next_order_id("YT")
            state.work_orders[remains_id] = WorkOrder(
                remains_id, "followup", "迁移：遗体进度待复核", [person.id], "待复核", state.day + 7,
                steps=[WorkStep("review", "核对遗体清单")],
                context={"old_mortuary_tasks": person.flags.get("old_mortuary_tasks", {})}
            )
        if person.flags.get("migration_review"):
            review_id = state.next_order_id("QY")
            state.work_orders[review_id] = WorkOrder(
                review_id, "followup", "迁移材料待复核", [person.id], "待复核", state.day + 7,
                steps=[WorkStep("review", "核对旧清单")]
            )
    state.logs = [str(item) for item in raw.get("logs", [])[-80:]]
    from .advanced_engine import ensure_advanced_state
    ensure_advanced_state(state)
    state.logs.append("v3.2 存档已在独立副本中迁移至 v3.5；旧清单的不确定项标记为待复核。")
    return state


def load_or_create(path: Path, seed: int) -> Tuple[GameState, Path, Optional[Path]]:
    path = Path(path)
    if not path.exists():
        state = initial_state(seed)
        save_state(state, path)
        return state, path, None
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise SaveError(f"存档无法解析，未进行任何写入：{exc}") from exc
    source_version = str(raw.get("version"))
    if source_version == "3.5":
        return state_from_dict(raw), path, None

    existing_target = path.with_name(f"{path.stem}-v3.5{path.suffix or '.json'}")
    if existing_target.exists():
        try:
            existing_raw = json.loads(existing_target.read_text(encoding="utf-8-sig"))
            if str(existing_raw.get("version")) == "3.5":
                return state_from_dict(existing_raw), existing_target, None
        except Exception:
            # 已有副本无效时不覆盖它；后续使用带时间戳的新目标。
            pass

    # 先在内存完整迁移并验证，然后备份原件，最后写独立目标。任何失败都不覆盖源文件。
    if source_version in {"3.3", "3.4"}:
        migrated = state_from_dict(raw)
        migrated.logs.append(f"v{source_version} 存档已升级为独立 v3.5 副本。")
    elif source_version == "3.2":
        migrated = migrate_v32(raw, seed)
    else:
        raise SaveError(f"不支持的存档版本：{source_version}；原文件未改动。")
    state_from_dict(state_to_dict(migrated))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.stem}.v{source_version}-backup-{stamp}{path.suffix or '.json'}")
    target = existing_target
    if target.exists():
        target = path.with_name(f"{path.stem}-v3.5-{stamp}{path.suffix or '.json'}")
    shutil.copy2(str(path), str(backup))
    save_state(migrated, target)
    return migrated, target, backup
