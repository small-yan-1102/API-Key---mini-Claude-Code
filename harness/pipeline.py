"""D1-D5 流水线编排引擎

PipelineRunner 顺序执行 Skill 链，支持：
- 按 Day 过滤执行
- 门控检查（prd-gate / release-gate）
- 状态持久化与断点续跑
- 产物存在性验证
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, List, Dict, Any

import yaml

from .config import HarnessConfig, load_config
from .skill_loader import load_skill
from .prompt_assembler import assemble_system
from .conversation import Conversation
from .phase_engine import (
    IterationContext,
    build_pipeline_user_message,
    check_gate_result,
    pipeline_ask_user_handler,
)
from .state import (
    PipelineState,
    PIPELINE_DAYS,
    ALL_PIPELINE_SKILLS,
    GATE_SKILLS,
    load_state,
    save_state,
    mark_skill_running,
    mark_skill_completed,
    mark_skill_failed,
    pause_pipeline,
    complete_pipeline,
    get_pending_skills,
)


# ---------------------------------------------------------------------------
# 预期产物注册表
# ---------------------------------------------------------------------------

EXPECTED_ARTIFACTS: Dict[str, List[str]] = {
    "test-prd-review": [
        "review/test-prd-summary.md",
        "review/test-prd-review-report.md",
    ],
    "prd-gate": [
        "review/prd-gate-result.md",
    ],
    "test-point-extraction": [
        "review/test-points.md",
    ],
    "tech-doc-review": [
        "review/tech-doc-review-report.md",
    ],
    "test-case-design": [],       # 动态: testcase/suite_*.md
    "test-case-review": [
        "review/case-review-report.md",
    ],
    "test-execution": [],         # 动态: report/*_report_*.md
    "bug-sync": [],               # 动态: report/bug-report-*.md
    "test-report": [],            # 动态: report/test-report-*.md
    "release-gate": [
        "review/release-gate-result.md",
    ],
}

# 动态产物的 glob 模式
DYNAMIC_ARTIFACT_PATTERNS: Dict[str, str] = {
    "test-case-design": "testcase/suite_*.md",
    "test-execution": "report/*_report_*.md",
    "bug-sync": "report/bug*.*",
    "test-report": "report/test*report*.*",
}

CONFIG_FILENAME = "harness-config.yaml"


# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------

def load_iteration_config(iteration_dir: Path) -> IterationContext:
    """从 harness-config.yaml 加载迭代上下文，不存在时使用默认值"""

    ctx = IterationContext(
        iteration_dir=iteration_dir,
        iteration_name=iteration_dir.name,
    )

    config_file = iteration_dir / CONFIG_FILENAME
    if not config_file.exists():
        return ctx

    raw = yaml.safe_load(config_file.read_text(encoding="utf-8")) or {}

    # iteration
    it = raw.get("iteration", {})
    ctx.version_info = it.get("version", "")

    # d1
    d1 = raw.get("d1", {})
    ctx.review_scope = d1.get("review_scope", ctx.review_scope)
    ctx.known_risks = d1.get("known_risks", ctx.known_risks)
    ctx.special_focus = d1.get("special_focus", ctx.special_focus)
    ctx.prd_path = d1.get("prd_path", ctx.prd_path)

    # d2
    d2 = raw.get("d2", {})
    ctx.tech_doc_path = d2.get("tech_doc_path", ctx.tech_doc_path)
    ctx.tech_review_mode = d2.get("review_mode", ctx.tech_review_mode)
    ctx.module_ids = d2.get("module_ids", ctx.module_ids)

    # d3
    d3 = raw.get("d3", {})
    ctx.test_case_mode = d3.get("mode", ctx.test_case_mode)
    ctx.priority_range = d3.get("priority_range", ctx.priority_range)

    # d4
    d4 = raw.get("d4", {})
    ctx.test_env_url = d4.get("test_env_url", ctx.test_env_url)
    ctx.test_account = d4.get("test_account", ctx.test_account)
    ctx.build_version = d4.get("build_version", ctx.build_version)

    # d5
    d5 = raw.get("d5", {})
    ctx.bug_output_format = d5.get("bug_output_format", ctx.bug_output_format)
    ctx.pass_rate_threshold = d5.get("pass_rate_threshold", ctx.pass_rate_threshold)
    ctx.block_skip_limit = d5.get("block_skip_limit", ctx.block_skip_limit)

    return ctx


def create_default_config(iteration_dir: Path) -> Path:
    """在迭代目录下生成默认 harness-config.yaml 模板"""
    config_file = iteration_dir / CONFIG_FILENAME
    if config_file.exists():
        return config_file

    template = (
        "# harness-config.yaml — Pipeline 配置\n"
        f"# 迭代: {iteration_dir.name}\n\n"
        "iteration:\n"
        f'  name: "{iteration_dir.name}"\n'
        '  version: ""\n\n'
        "d1:\n"
        '  review_scope: "全量审阅"\n'
        '  known_risks: "无"\n'
        '  special_focus: "无"\n'
        '  prd_path: "input/prd/*.md"\n\n'
        "d2:\n"
        '  tech_doc_path: "input/tech/*.md"\n'
        '  review_mode: "全量审阅"\n'
        '  module_ids: "main"\n\n'
        "d3:\n"
        '  mode: "Mode A"\n'
        '  priority_range: "P0-P3"\n\n'
        "d4:\n"
        '  test_env_url: ""\n'
        '  test_account: ""\n'
        '  build_version: "未知"\n\n'
        "d5:\n"
        '  bug_output_format: "Markdown"\n'
        '  pass_rate_threshold: "90%"\n'
        '  block_skip_limit: "20%"\n'
    )
    config_file.write_text(template, encoding="utf-8")
    return config_file


# ---------------------------------------------------------------------------
# PipelineRunner
# ---------------------------------------------------------------------------

class PipelineRunner:
    """D1-D5 流水线编排器"""

    def __init__(
        self,
        config: HarnessConfig,
        iteration_dir: Path,
        mock: bool = False,
        event_handler: Optional[callable] = None,
    ):
        self.config = config
        self.iteration_dir = iteration_dir
        self.mock = mock
        self.event_handler = event_handler  # Web UI SSE 事件回调
        self.ctx: Optional[IterationContext] = None
        self.state: Optional[PipelineState] = None

    def run(
        self,
        day: Optional[str] = None,
        resume: bool = False,
        dry_run: bool = False,
    ) -> None:
        """执行流水线"""

        # 1. 加载配置和状态
        self.ctx = load_iteration_config(self.iteration_dir)
        self.state = load_state(self.iteration_dir, self.ctx.iteration_name)

        # 2. 确定执行序列
        if resume and self.state.pipeline_status == "paused":
            # 从暂停点恢复
            resume_skill = self.state.resume_from
            if resume_skill:
                pending = self._get_skills_from(resume_skill, day)
            else:
                pending = get_pending_skills(self.state, day)
            self.state.pipeline_status = "running"
            self.state.pause_reason = None
        else:
            pending = get_pending_skills(self.state, day)

        if not pending:
            scope = f" ({day})" if day else ""
            print(f"所有 Skill{scope} 已完成，无需执行。")
            return

        # 3. dry-run 模式
        if dry_run:
            self._print_plan(pending, day)
            return

        # 4. 逐个执行
        print(f"\nPipeline: {self.ctx.iteration_name}")
        print(f"Scope: {day or 'D1-D5 全量'}")
        print(f"Skills: {len(pending)} pending")
        print(f"{'=' * 55}\n")

        for skill_name in pending:
            success = self._run_single_skill(skill_name)
            if not success:
                break  # 门控失败或异常，停止流水线

        # 5. 检查是否全部完成
        remaining = get_pending_skills(self.state, day)
        if not remaining and self.state.pipeline_status == "running":
            if day:
                print(f"\n{day} 全部完成。")
            else:
                complete_pipeline(self.state)
                save_state(self.state, self.iteration_dir)
                print(f"\nPipeline 全部完成！")

    def _run_single_skill(self, skill_name: str) -> bool:
        """执行单个 Skill，返回是否成功"""
        day = None
        for d, skills in PIPELINE_DAYS.items():
            if skill_name in skills:
                day = d
                break

        self._emit("skill_start", {"skill": skill_name, "day": day})
        print(f"{'─' * 55}")
        print(f"  [{day}] {skill_name}")
        print(f"{'─' * 55}")

        # 标记 running
        mark_skill_running(self.state, skill_name)
        save_state(self.state, self.iteration_dir)

        try:
            # 加载 Skill
            skill = load_skill(skill_name, self.config)
            system = assemble_system(skill, self.config, pipeline_mode=True)
            user_message = build_pipeline_user_message(skill_name, self.ctx)

            # 创建 Conversation（Pipeline 模式自动应答 + 事件转发）
            conv = Conversation(
                self.config,
                mock=self.mock,
                ask_user_handler=pipeline_ask_user_handler,
                output_handler=self.event_handler,
            )
            conv.run(system, user_message)

            # 验证产物
            artifacts = self._verify_artifacts(skill_name)

            # 门控检查
            if skill_name in GATE_SKILLS:
                try:
                    gate_result = check_gate_result(self.iteration_dir, skill_name)
                except (FileNotFoundError, ValueError) as e:
                    print(f"\n  [!] 门控结果解析失败: {e}")
                    gate_result = "fail"

                mark_skill_completed(self.state, skill_name, artifacts, gate_result)
                save_state(self.state, self.iteration_dir)

                if gate_result == "fail":
                    self._emit("gate_fail", {"skill": skill_name})
                    self._handle_gate_failure(skill_name)
                    return False
                else:
                    self._emit("skill_complete", {"skill": skill_name, "artifacts": artifacts, "gate_result": "pass"})
                    print(f"\n  [GATE PASS] {skill_name}")
            else:
                mark_skill_completed(self.state, skill_name, artifacts)
                save_state(self.state, self.iteration_dir)
                self._emit("skill_complete", {"skill": skill_name, "artifacts": artifacts})

            print(f"  -> completed ({len(artifacts)} artifacts)")
            print(f"  {conv.get_usage_summary()}\n")
            return True

        except KeyboardInterrupt:
            mark_skill_failed(self.state, skill_name, "用户中断")
            save_state(self.state, self.iteration_dir)
            print(f"\n  [Interrupted] 状态已保存")
            raise

        except Exception as e:
            mark_skill_failed(self.state, skill_name, str(e))
            save_state(self.state, self.iteration_dir)
            print(f"\n  [Error] {skill_name} failed: {e}")
            print(f"  状态已保存。恢复命令: harness pipeline run ... --resume")
            return False

    def _verify_artifacts(self, skill_name: str) -> List[str]:
        """验证 Skill 产物是否存在，返回已确认的产物路径列表"""
        found: List[str] = []

        # 静态产物
        for rel in EXPECTED_ARTIFACTS.get(skill_name, []):
            if (self.iteration_dir / rel).exists():
                found.append(rel)

        # 动态产物
        pattern = DYNAMIC_ARTIFACT_PATTERNS.get(skill_name)
        if pattern:
            for p in self.iteration_dir.glob(pattern):
                rel = str(p.relative_to(self.iteration_dir)).replace("\\", "/")
                if rel not in found:
                    found.append(rel)

        return found

    def _handle_gate_failure(self, skill_name: str) -> None:
        """处理门控失败"""
        pause_pipeline(
            self.state,
            reason=f"gate_fail:{skill_name}",
            resume_from=skill_name,
        )
        save_state(self.state, self.iteration_dir)

        result_file = {"prd-gate": "review/prd-gate-result.md",
                       "release-gate": "review/release-gate-result.md"}.get(skill_name, "")

        print(f"\n  {'=' * 50}")
        print(f"  GATE FAIL: {skill_name}")
        print(f"  Pipeline 已暂停。")
        print(f"  ")
        print(f"  详情: {result_file}")
        print(f"  ")
        print(f"  修复后执行:")
        print(f"    1. 修复上游问题")
        print(f"    2. harness pipeline reset <iteration> {skill_name}")
        print(f"    3. harness pipeline run <iteration> --resume")
        print(f"  {'=' * 50}")

    def _get_skills_from(self, skill_name: str, day: Optional[str]) -> List[str]:
        """获取从指定 Skill 开始的待执行列表"""
        try:
            idx = ALL_PIPELINE_SKILLS.index(skill_name)
        except ValueError:
            return get_pending_skills(self.state, day)

        candidates = ALL_PIPELINE_SKILLS[idx:]
        if day:
            day_skills = set(PIPELINE_DAYS.get(day, []))
            candidates = [s for s in candidates if s in day_skills]

        return [
            s for s in candidates
            if self.state.skills.get(s, {}).get("status") in ("pending", "failed")
        ]

    def _emit(self, event_type: str, data: dict) -> None:
        """发射 Pipeline 级事件到 Web UI"""
        if self.event_handler:
            self.event_handler(event_type, data)

    def _print_plan(self, skills: List[str], day: Optional[str]) -> None:
        """打印执行计划（dry-run 模式）"""
        scope = day or "D1-D5"
        print(f"\n{'=' * 55}")
        print(f"  Pipeline Execution Plan ({scope})")
        print(f"  Iteration: {self.ctx.iteration_name}")
        print(f"{'=' * 55}\n")

        for i, skill_name in enumerate(skills, 1):
            skill_day = None
            for d, ss in PIPELINE_DAYS.items():
                if skill_name in ss:
                    skill_day = d
                    break
            gate_marker = " (GATE)" if skill_name in GATE_SKILLS else ""
            status = self.state.skills.get(skill_name, {}).get("status", "pending")
            print(f"  {i}. [{skill_day}] {skill_name}{gate_marker}  [{status}]")

        print(f"\n  Total: {len(skills)} skills to execute")
        print(f"  Use --mock to test without API, or remove --dry-run to execute.\n")


# ---------------------------------------------------------------------------
# 状态格式化（给 CLI status 命令用）
# ---------------------------------------------------------------------------

def format_pipeline_status(state: PipelineState, iteration_dir: Path) -> str:
    """格式化流水线状态为可读表格"""
    lines = [
        f"Iteration: {state.iteration}",
        f"Status:    {state.pipeline_status}",
    ]
    if state.pause_reason:
        lines.append(f"Paused:    {state.pause_reason}")
    if state.resume_from:
        lines.append(f"Resume:    {state.resume_from}")
    lines.append(f"Updated:   {state.updated_at}")
    lines.append("")
    lines.append(f"  {'Day':<4} {'Skill':<30} {'Status':<12} {'Gate':<6} {'Artifacts'}")
    lines.append(f"  {'─'*4} {'─'*30} {'─'*12} {'─'*6} {'─'*20}")

    for day_name in ["D1", "D2", "D3", "D4", "D5"]:
        for skill_name in PIPELINE_DAYS[day_name]:
            ss = state.skills.get(skill_name, {})
            status = ss.get("status", "pending")
            gate = ss.get("gate_result", "-") or "-"
            arts = len(ss.get("artifacts", []))
            art_str = f"{arts} files" if arts > 0 else "-"
            lines.append(f"  {day_name:<4} {skill_name:<30} {status:<12} {gate:<6} {art_str}")

    return "\n".join(lines)
