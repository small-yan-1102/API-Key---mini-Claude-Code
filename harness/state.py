"""Pipeline 状态管理 — harness-state.json 读写

状态文件位于迭代目录下：iterations/{name}/harness-state.json
记录每个 Skill 的执行状态、产物路径和门控结果。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict


# ---------------------------------------------------------------------------
# D1-D5 流水线静态定义
# ---------------------------------------------------------------------------

PIPELINE_DAYS: Dict[str, List[str]] = {
    "D1": ["test-prd-review", "prd-gate", "test-point-extraction"],
    "D2": ["tech-doc-review"],
    "D3": ["test-case-design", "test-case-review"],
    "D4": ["test-execution"],
    "D5": ["bug-sync", "test-report", "release-gate"],
}

# 有序全量列表
ALL_PIPELINE_SKILLS: List[str] = [
    skill for day in ["D1", "D2", "D3", "D4", "D5"]
    for skill in PIPELINE_DAYS[day]
]

GATE_SKILLS = {"prd-gate", "release-gate"}

STATE_FILENAME = "harness-state.json"


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass
class SkillState:
    """单个 Skill 的执行状态"""
    status: str = "pending"               # pending | running | completed | skipped | failed
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    artifacts: List[str] = field(default_factory=list)
    gate_result: Optional[str] = None     # pass | fail（仅门控 Skill）
    error: Optional[str] = None


@dataclass
class PipelineState:
    """完整流水线状态，序列化为 harness-state.json"""
    version: int = 1
    iteration: str = ""
    created_at: str = ""
    updated_at: str = ""
    pipeline_status: str = "pending"      # pending | running | paused | completed | failed
    skills: Dict[str, dict] = field(default_factory=dict)  # name -> SkillState as dict
    current_day: Optional[str] = None
    current_skill: Optional[str] = None
    pause_reason: Optional[str] = None
    resume_from: Optional[str] = None


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    """当前时间 ISO 格式"""
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _skill_day(skill_name: str) -> Optional[str]:
    """根据 Skill 名返回所属 Day"""
    for day, skills in PIPELINE_DAYS.items():
        if skill_name in skills:
            return day
    return None


def _ensure_skill(state: PipelineState, skill_name: str) -> dict:
    """确保 state.skills 中存在指定 Skill 条目"""
    if skill_name not in state.skills:
        state.skills[skill_name] = asdict(SkillState())
    return state.skills[skill_name]


# ---------------------------------------------------------------------------
# 状态文件读写
# ---------------------------------------------------------------------------

def load_state(iteration_dir: Path, iteration_name: str = "") -> PipelineState:
    """从迭代目录加载 harness-state.json

    文件不存在时返回初始状态（所有 Skill 为 pending）。
    """
    state_file = iteration_dir / STATE_FILENAME

    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            state = PipelineState(
                version=data.get("version", 1),
                iteration=data.get("iteration", iteration_name),
                created_at=data.get("created_at", ""),
                updated_at=data.get("updated_at", ""),
                pipeline_status=data.get("pipeline_status", "pending"),
                skills=data.get("skills", {}),
                current_day=data.get("current_day"),
                current_skill=data.get("current_skill"),
                pause_reason=data.get("pause_reason"),
                resume_from=data.get("resume_from"),
            )
            # 确保所有 pipeline skill 都有条目
            for s in ALL_PIPELINE_SKILLS:
                _ensure_skill(state, s)
            return state
        except (json.JSONDecodeError, KeyError):
            pass  # 文件损坏，回退到全新状态

    # 全新状态
    now = _now_iso()
    state = PipelineState(
        iteration=iteration_name or iteration_dir.name,
        created_at=now,
        updated_at=now,
    )
    for s in ALL_PIPELINE_SKILLS:
        state.skills[s] = asdict(SkillState())
    return state


def save_state(state: PipelineState, iteration_dir: Path) -> None:
    """原子写入 harness-state.json（先写 .tmp 再 rename）"""
    state.updated_at = _now_iso()

    state_file = iteration_dir / STATE_FILENAME
    tmp_file = iteration_dir / f"{STATE_FILENAME}.tmp"

    data = {
        "version": state.version,
        "iteration": state.iteration,
        "created_at": state.created_at,
        "updated_at": state.updated_at,
        "pipeline_status": state.pipeline_status,
        "skills": state.skills,
        "current_day": state.current_day,
        "current_skill": state.current_skill,
        "pause_reason": state.pause_reason,
        "resume_from": state.resume_from,
    }

    tmp_file.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_file.replace(state_file)


# ---------------------------------------------------------------------------
# 状态转换
# ---------------------------------------------------------------------------

def mark_skill_running(state: PipelineState, skill_name: str) -> None:
    """将 Skill 标记为 running"""
    ss = _ensure_skill(state, skill_name)
    ss["status"] = "running"
    ss["started_at"] = _now_iso()
    ss["error"] = None
    state.current_skill = skill_name
    state.current_day = _skill_day(skill_name)
    state.pipeline_status = "running"


def mark_skill_completed(
    state: PipelineState,
    skill_name: str,
    artifacts: List[str],
    gate_result: Optional[str] = None,
) -> None:
    """将 Skill 标记为 completed，记录产物和门控结果"""
    ss = _ensure_skill(state, skill_name)
    ss["status"] = "completed"
    ss["completed_at"] = _now_iso()
    ss["artifacts"] = artifacts
    if gate_result is not None:
        ss["gate_result"] = gate_result


def mark_skill_failed(state: PipelineState, skill_name: str, error: str) -> None:
    """将 Skill 标记为 failed"""
    ss = _ensure_skill(state, skill_name)
    ss["status"] = "failed"
    ss["completed_at"] = _now_iso()
    ss["error"] = error


def pause_pipeline(state: PipelineState, reason: str, resume_from: str) -> None:
    """暂停流水线（门控失败时调用）"""
    state.pipeline_status = "paused"
    state.pause_reason = reason
    state.resume_from = resume_from


def complete_pipeline(state: PipelineState) -> None:
    """标记流水线完成"""
    state.pipeline_status = "completed"
    state.pause_reason = None
    state.resume_from = None


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------

def get_pending_skills(state: PipelineState, day: Optional[str] = None) -> List[str]:
    """获取待执行的 Skill 列表（排除已完成/已跳过的）"""
    if day:
        candidates = PIPELINE_DAYS.get(day, [])
    else:
        candidates = ALL_PIPELINE_SKILLS

    return [
        s for s in candidates
        if state.skills.get(s, {}).get("status") in ("pending", "failed")
    ]


def cascade_reset(state: PipelineState, skill_name: str) -> List[str]:
    """级联重置：将指定 Skill 及其后续全部重置为 pending

    返回被重置的 Skill 名称列表。
    """
    try:
        idx = ALL_PIPELINE_SKILLS.index(skill_name)
    except ValueError:
        return []

    reset_list = ALL_PIPELINE_SKILLS[idx:]
    for s in reset_list:
        state.skills[s] = asdict(SkillState())

    # 恢复流水线状态
    state.pipeline_status = "pending" if idx == 0 else "running"
    state.pause_reason = None
    state.resume_from = skill_name

    return reset_list
