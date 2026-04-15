"""Phase 0 自动填充 + 门控结果解析

Pipeline 模式下，为每个 Skill 构造预填 Phase 0 答案的 user_message，
让模型跳过 ask_user 直接进入 Phase 1。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Callable, Dict


# ---------------------------------------------------------------------------
# 迭代上下文（从 harness-config.yaml 加载）
# ---------------------------------------------------------------------------

@dataclass
class IterationContext:
    """Pipeline 执行所需的全部迭代上下文"""

    iteration_dir: Path = field(default_factory=lambda: Path("."))
    iteration_name: str = ""

    # D1
    prd_path: str = "input/prd/*.md"
    review_scope: str = "全量审阅"
    known_risks: str = "无"
    special_focus: str = "无"

    # D2
    tech_doc_path: str = "input/tech/*.md"
    tech_review_mode: str = "全量审阅"
    module_ids: str = "main"

    # D3
    test_case_mode: str = "Mode A"
    priority_range: str = "P0-P3"

    # D4
    test_env_url: str = ""
    test_account: str = ""
    build_version: str = "未知"

    # D5
    bug_output_format: str = "Markdown"
    pass_rate_threshold: str = "90%"
    block_skip_limit: str = "20%"
    version_info: str = ""


# ---------------------------------------------------------------------------
# Phase 0 消息构建器（每个 Skill 一个）
# ---------------------------------------------------------------------------

def _build_phase0_test_prd_review(ctx: IterationContext) -> str:
    """test-prd-review Phase 0: 3 个问题"""
    return (
        f"请执行 test-prd-review 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 审阅范围：{ctx.review_scope}\n"
        f"2. 已知风险：{ctx.known_risks}\n"
        f"3. 特别关注：{ctx.special_focus}\n"
    )


def _build_phase0_prd_gate(ctx: IterationContext) -> str:
    """prd-gate Phase 0: 1 个问题"""
    return (
        f"请执行 prd-gate 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. PRD 审阅报告路径：review/test-prd-review-report.md\n"
    )


def _build_phase0_test_point_extraction(ctx: IterationContext) -> str:
    """test-point-extraction Phase 0: 4 个问题"""
    return (
        f"请执行 test-point-extraction 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. PRD 审阅摘要路径：review/test-prd-summary.md\n"
        f"2. PRD 审阅报告路径：review/test-prd-review-report.md\n"
        f"3. 提炼范围：{ctx.review_scope}\n"
        f"4. 历史知识补充：无补充，完全依赖知识库\n"
    )


def _build_phase0_tech_doc_review(ctx: IterationContext) -> str:
    """tech-doc-review Phase 0: 5 个问题"""
    return (
        f"请执行 tech-doc-review 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 审阅范围：{ctx.review_scope}\n"
        f"2. 审阅模式：{ctx.tech_review_mode}\n"
        f"3. 模块标识：{ctx.module_ids}\n"
        f"4. 文档路径：技术文档 {ctx.tech_doc_path}，PRD {ctx.prd_path}\n"
        f"5. 历史汇总报告：从头开始\n"
    )


def _build_phase0_test_case_design(ctx: IterationContext) -> str:
    """test-case-design Phase 0: 4 个问题"""
    return (
        f"请执行 test-case-design 工作流（{ctx.test_case_mode}）。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 测试范围：{ctx.review_scope}\n"
        f"2. 优先级范围：{ctx.priority_range}\n"
        f"3. 模式确认：{ctx.test_case_mode}。PRD 路径：{ctx.prd_path}\n"
        f"4. 业务约束文档：如果存在请加载，不存在则基于 PRD 生成。\n"
    )


def _build_phase0_test_case_review(ctx: IterationContext) -> str:
    """test-case-review Phase 0: 5 个问题"""
    return (
        f"请执行 test-case-review 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. UI 用例路径：testcase/ 目录下的用例文件\n"
        f"2. 接口用例路径：按默认路径\n"
        f"3. 测试点清单路径：review/test-points.md\n"
        f"4. 技术文档路径：{ctx.tech_doc_path}\n"
        f"5. 审核范围：{ctx.review_scope}\n"
    )


def _build_phase0_test_execution(ctx: IterationContext) -> str:
    """test-execution Phase 0: 5 个问题"""
    return (
        f"请执行 test-execution 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 测试用例文件路径：testcase/*.md\n"
        f"2. 执行范围：执行全部用例\n"
        f"3. 环境配置：测试环境 URL {ctx.test_env_url}，"
        f"测试账号 {ctx.test_account}\n"
        f"4. 构建版本号：{ctx.build_version}\n"
        f"5. 数据准备报告：按默认路径检查\n"
    )


def _build_phase0_bug_sync(ctx: IterationContext) -> str:
    """bug-sync Phase 0: 3 个问题"""
    return (
        f"请执行 bug-sync 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 执行报告路径：按默认路径（取最新一份）\n"
        f"2. 输出格式：{ctx.bug_output_format}\n"
        f"3. 缺陷优先级映射：按默认规则\n"
    )


def _build_phase0_test_report(ctx: IterationContext) -> str:
    """test-report Phase 0: 3 个问题"""
    return (
        f"请执行 test-report 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 执行报告：按默认路径（取最新一份）\n"
        f"2. 缺陷清单：按默认路径（取最新一份）\n"
        f"3. 版本信息：{ctx.version_info or ctx.iteration_name}\n"
    )


def _build_phase0_release_gate(ctx: IterationContext) -> str:
    """release-gate Phase 0: 5 个问题"""
    return (
        f"请执行 release-gate 工作流。\n\n"
        f"以下是 Phase 0 的回答：\n"
        f"1. 执行报告路径：按默认路径（取最新一份）\n"
        f"2. 测试报告路径：按默认路径（取最新一份）\n"
        f"3. 通过率阈值：{ctx.pass_rate_threshold}\n"
        f"4. 阻塞/跳过比例上限：{ctx.block_skip_limit}\n"
        f"5. Major 缺陷阈值：仅展示不阻塞\n"
    )


# 注册表
PHASE0_BUILDERS: Dict[str, Callable[[IterationContext], str]] = {
    "test-prd-review": _build_phase0_test_prd_review,
    "prd-gate": _build_phase0_prd_gate,
    "test-point-extraction": _build_phase0_test_point_extraction,
    "tech-doc-review": _build_phase0_tech_doc_review,
    "test-case-design": _build_phase0_test_case_design,
    "test-case-review": _build_phase0_test_case_review,
    "test-execution": _build_phase0_test_execution,
    "bug-sync": _build_phase0_bug_sync,
    "test-report": _build_phase0_test_report,
    "release-gate": _build_phase0_release_gate,
}


# ---------------------------------------------------------------------------
# Pipeline 用户消息构建
# ---------------------------------------------------------------------------

def build_pipeline_user_message(skill_name: str, ctx: IterationContext) -> str:
    """构建 Pipeline 模式的 user_message（含 Phase 0 预填答案）"""

    builder = PHASE0_BUILDERS.get(skill_name)
    if not builder:
        return f"请执行 {skill_name} 工作流。按默认参数执行。"

    phase0_message = builder(ctx)

    preamble = (
        "【Pipeline 模式】本次执行由 Harness Pipeline 自动驱动。\n"
        "Phase 0 的所有问题已在下方预先回答，请直接跳过 ask_user 调用，"
        "使用下方提供的回答作为定向上下文，直接进入 Phase 1。\n"
        f"迭代目录：{ctx.iteration_dir}\n\n"
    )

    return preamble + phase0_message


# ---------------------------------------------------------------------------
# 门控结果解析
# ---------------------------------------------------------------------------

GATE_RESULT_FILES: Dict[str, str] = {
    "prd-gate": "review/prd-gate-result.md",
    "release-gate": "review/release-gate-result.md",
}


def check_gate_result(iteration_dir: Path, skill_name: str) -> str:
    """读取门控结果文件，解析通过/不通过

    Returns: "pass" 或 "fail"
    Raises: FileNotFoundError 如果门控文件不存在
    Raises: ValueError 如果无法解析结论
    """
    rel_path = GATE_RESULT_FILES.get(skill_name)
    if not rel_path:
        raise ValueError(f"'{skill_name}' 不是门控 Skill")

    gate_file = iteration_dir / rel_path
    if not gate_file.exists():
        raise FileNotFoundError(f"门控结果文件不存在: {gate_file}")

    content = gate_file.read_text(encoding="utf-8")
    return _parse_gate_conclusion(content)


def _parse_gate_conclusion(content: str) -> str:
    """从门控报告内容中解析结论

    扫描前 30 行，"不通过" 优先于 "通过"（因为 "不通过" 包含 "通过"）。
    """
    lines = content.splitlines()[:30]

    for line in lines:
        if "不通过" in line:
            return "fail"

    for line in lines:
        if "通过" in line:
            return "pass"

    raise ValueError("无法从门控报告中解析通过/不通过结论")


# ---------------------------------------------------------------------------
# Pipeline 模式 ask_user 自动应答
# ---------------------------------------------------------------------------

def pipeline_ask_user_handler(question: str) -> str:
    """Pipeline 模式下自动回答 ask_user 调用

    Phase 0 问题不应到达这里（已在 user_message 中预填），
    这是兜底机制，对非 Phase 0 的确认类问题统一肯定回答。
    """
    return "是的，按默认来。继续执行。"
