"""Mini Claude Code Harness — CLI 入口

用法：
  python -m harness list                          列出所有可用 Skill
  python -m harness invoke <skill> [-m "消息"]     执行单个 Skill
  python -m harness info <skill>                   查看 Skill 详情
"""

import sys
import argparse

from .config import load_config
from .skill_loader import load_skill, list_skills
from .prompt_assembler import assemble_system
from .conversation import Conversation


# ---------------------------------------------------------------------------
# 子命令实现
# ---------------------------------------------------------------------------

def cmd_list(_args: argparse.Namespace) -> None:
    """列出所有可用 Skill，按 Pattern 分组"""
    config = load_config()
    skills = list_skills(config)

    groups: dict[str, list] = {"A": [], "B": [], "C": []}
    for s in skills:
        groups.setdefault(s.pattern, []).append(s)

    labels = {
        "A": "Pure HE (Harness Engineering Base)",
        "B": "Base + Override",
        "C": "Project Exclusive",
    }

    total = 0
    for pattern in ["A", "B", "C"]:
        group = groups.get(pattern, [])
        if not group:
            continue
        total += len(group)
        print(f"\n{'=' * 55}")
        print(f"  Pattern {pattern}: {labels[pattern]} ({len(group)})")
        print(f"{'=' * 55}")
        for s in group:
            ver = f"v{s.version}" if s.version else ""
            print(f"  {s.name:<42} {ver}")

    print(f"\nTotal: {total} skills")


def cmd_info(args: argparse.Namespace) -> None:
    """查看 Skill 详细信息"""
    config = load_config()

    try:
        skill = load_skill(args.skill, config)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)

    print(f"Skill:       {skill.name}")
    print(f"Pattern:     {skill.pattern}")
    print(f"Version:     {skill.version or 'N/A'}")
    print(f"Description: {skill.description or 'N/A'}")
    print(f"SKILL.md:    {skill.skill_path or 'N/A'}")
    if skill.override_path:
        print(f"OVERRIDES:   {skill.override_path}")
    if skill.base_skill_dir:
        print(f"Base Dir:    {skill.base_skill_dir}")
    if skill.project_skill_dir:
        print(f"Project Dir: {skill.project_skill_dir}")
    if skill.triggers:
        print(f"Triggers:    {', '.join(skill.triggers[:5])}")
        if len(skill.triggers) > 5:
            print(f"             ... +{len(skill.triggers) - 5} more")

    # 显示 SKILL.md 大小
    if skill.skill_content:
        lines = skill.skill_content.count("\n") + 1
        chars = len(skill.skill_content)
        print(f"SKILL Size:  {lines} lines / {chars:,} chars")
    if skill.override_content:
        lines = skill.override_content.count("\n") + 1
        chars = len(skill.override_content)
        print(f"OVERRIDE:    {lines} lines / {chars:,} chars")


def cmd_invoke(args: argparse.Namespace) -> None:
    """执行单个 Skill（支持 --dry-run 模式）"""
    config = load_config()

    # 加载 Skill
    try:
        skill = load_skill(args.skill, config)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)

    print(f"Skill:   {skill.name} (Pattern {skill.pattern})")
    print(f"Version: {skill.version or 'N/A'}")
    print(f"Model:   {config.model}")

    if skill.skill_path:
        print(f"SKILL:   {skill.skill_path}")
    if skill.override_path:
        print(f"OVERRIDE: {skill.override_path}")

    # 拼装 system prompt
    system = assemble_system(skill, config)

    # 用户消息
    if args.message:
        user_message = args.message
    else:
        user_message = f"请执行 {skill.name} 工作流。"

    # ── dry-run 模式：打印 prompt 统计后退出 ──
    if args.dry_run:
        _print_dry_run(system, user_message, skill)
        return

    # ── mock 或正式执行 ──
    mock_mode = getattr(args, "mock", False)

    if not mock_mode and not config.api_key:
        print("Error: ANTHROPIC_API_KEY not set")
        print("  Set it in .env file or as environment variable")
        print("  Or use --mock to test without API Key")
        sys.exit(1)

    total_chars = sum(len(b.get("text", "")) for b in system)
    print(f"System:  {total_chars:,} chars ({len(system)} blocks)")

    mode_label = "MOCK mode" if mock_mode else "conversation"
    print(f"\n{'=' * 60}")
    print(f"Starting {mode_label}...")
    print(f"{'=' * 60}\n")

    conv = Conversation(config, mock=mock_mode)
    try:
        conv.run(system, user_message)
    except KeyboardInterrupt:
        print("\n\n[Interrupted]")
    except Exception as e:
        print(f"\n[Error] {e}")

    print(f"\n{'=' * 60}")
    print(conv.get_usage_summary())


# ---------------------------------------------------------------------------
# Pipeline 子命令
# ---------------------------------------------------------------------------

def _resolve_iteration_dir(args: argparse.Namespace) -> "Path":
    """解析迭代目录路径"""
    from pathlib import Path
    config = load_config()
    iteration_dir = config.target_project / "iterations" / args.iteration
    if not iteration_dir.exists():
        # 尝试模糊匹配
        candidates = list((config.target_project / "iterations").glob(f"*{args.iteration}*"))
        if len(candidates) == 1:
            iteration_dir = candidates[0]
        elif len(candidates) > 1:
            print(f"Error: 多个匹配: {[c.name for c in candidates]}")
            sys.exit(1)
        else:
            print(f"Error: 迭代目录不存在: {iteration_dir}")
            iters_dir = config.target_project / "iterations"
            if iters_dir.exists():
                avail = [d.name for d in iters_dir.iterdir() if d.is_dir()]
                if avail:
                    print(f"  可用: {avail}")
            sys.exit(1)
    return iteration_dir


def cmd_pipeline_init(args: argparse.Namespace) -> None:
    """初始化迭代的 Pipeline 配置"""
    from .pipeline import create_default_config
    from .state import load_state, save_state

    iteration_dir = _resolve_iteration_dir(args)
    config_file = create_default_config(iteration_dir)
    state = load_state(iteration_dir)
    save_state(state, iteration_dir)

    print(f"Pipeline initialized for: {iteration_dir.name}")
    print(f"  Config: {config_file}")
    print(f"  State:  {iteration_dir / 'harness-state.json'}")
    print(f"\n  Next: edit {config_file.name} then run:")
    print(f"    python -m harness pipeline run \"{args.iteration}\" --dry-run")


def cmd_pipeline_run(args: argparse.Namespace) -> None:
    """运行 Pipeline"""
    from .pipeline import PipelineRunner

    config = load_config()
    iteration_dir = _resolve_iteration_dir(args)
    mock = getattr(args, "mock", False)

    if not mock and not config.api_key:
        print("Error: API Key not set. Use --mock or configure .env")
        sys.exit(1)

    runner = PipelineRunner(config, iteration_dir, mock=mock)
    runner.run(
        day=getattr(args, "day", None),
        resume=getattr(args, "resume", False),
        dry_run=getattr(args, "dry_run", False),
    )


def cmd_pipeline_status(args: argparse.Namespace) -> None:
    """显示 Pipeline 状态"""
    from .state import load_state
    from .pipeline import format_pipeline_status

    iteration_dir = _resolve_iteration_dir(args)
    state = load_state(iteration_dir)
    print(format_pipeline_status(state, iteration_dir))


def cmd_pipeline_reset(args: argparse.Namespace) -> None:
    """级联重置 Skill"""
    from .state import load_state, save_state, cascade_reset

    iteration_dir = _resolve_iteration_dir(args)
    state = load_state(iteration_dir)
    reset_list = cascade_reset(state, args.skill)

    if not reset_list:
        print(f"Error: '{args.skill}' not found in pipeline")
        sys.exit(1)

    save_state(state, iteration_dir)
    print(f"Reset {len(reset_list)} skills to pending:")
    for s in reset_list:
        print(f"  - {s}")
    print(f"\nRun: python -m harness pipeline run \"{args.iteration}\" --resume")


def _print_dry_run(system: list, user_message: str, skill) -> None:
    """dry-run 模式：打印 system prompt 逐层统计和首条用户消息"""
    print(f"\n{'=' * 60}")
    print("  DRY RUN — prompt assembly only, no API call")
    print(f"{'=' * 60}")

    layer_names = ["Layer 1: rules + CLAUDE.md", "Layer 2: SKILL + OVERRIDE", "Layer 3: Harness role"]
    total_chars = 0

    for i, block in enumerate(system):
        text = block.get("text", "")
        chars = len(text)
        lines = text.count("\n") + 1
        cached = "cached" if block.get("cache_control") else "no-cache"
        label = layer_names[i] if i < len(layer_names) else f"Layer {i+1}"
        print(f"\n  [{label}]  {chars:,} chars / {lines} lines  ({cached})")

        # 打印前 3 行预览
        preview_lines = text.splitlines()[:3]
        for pl in preview_lines:
            truncated = (pl[:100] + "...") if len(pl) > 100 else pl
            print(f"    | {truncated}")
        if lines > 3:
            print(f"    | ... ({lines - 3} more lines)")

        total_chars += chars

    print(f"\n  Total system: {total_chars:,} chars")
    print(f"  Estimated tokens: ~{total_chars // 4:,} (chars/4 rough estimate)")

    print(f"\n  User message: {user_message!r}")

    # Skill 目录内容概览
    skill_dir = skill.base_skill_dir or skill.project_skill_dir
    if skill_dir and skill_dir.exists():
        from pathlib import Path
        files = sorted(f.name for f in skill_dir.iterdir() if f.is_file())
        subdirs = sorted(d.name for d in skill_dir.iterdir() if d.is_dir())
        print(f"\n  Skill directory: {skill_dir}")
        if files:
            print(f"    Files:  {', '.join(files)}")
        if subdirs:
            print(f"    Dirs:   {', '.join(subdirs)}")

    print()


# ---------------------------------------------------------------------------
# CLI 主入口
# ---------------------------------------------------------------------------

def main() -> None:
    """CLI 入口"""
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Mini Claude Code Harness -- AI Skill Runner",
    )
    subparsers = parser.add_subparsers(dest="command")

    # list
    sp_list = subparsers.add_parser("list", help="List all available skills")
    sp_list.set_defaults(func=cmd_list)

    # info
    sp_info = subparsers.add_parser("info", help="Show skill details")
    sp_info.add_argument("skill", help="Skill name (e.g. test-prd-review)")
    sp_info.set_defaults(func=cmd_info)

    # invoke
    sp_invoke = subparsers.add_parser("invoke", help="Invoke a skill")
    sp_invoke.add_argument("skill", help="Skill name (e.g. test-prd-review)")
    sp_invoke.add_argument("-m", "--message", help="User message (overrides default trigger)")
    sp_invoke.add_argument("--dry-run", action="store_true", help="Print prompt stats without calling API")
    sp_invoke.add_argument("--mock", action="store_true", help="Use mock API responses (no API Key needed)")
    sp_invoke.set_defaults(func=cmd_invoke)

    # pipeline 子命令组
    sp_pipe = subparsers.add_parser("pipeline", help="D1-D5 pipeline orchestration")
    pipe_sub = sp_pipe.add_subparsers(dest="pipeline_command")

    sp_init = pipe_sub.add_parser("init", help="Initialize pipeline config for an iteration")
    sp_init.add_argument("iteration", help="Iteration directory name (under iterations/)")
    sp_init.set_defaults(func=cmd_pipeline_init)

    sp_run = pipe_sub.add_parser("run", help="Run pipeline")
    sp_run.add_argument("iteration", help="Iteration directory name")
    sp_run.add_argument("--day", choices=["D1", "D2", "D3", "D4", "D5"], help="Run specific day only")
    sp_run.add_argument("--resume", action="store_true", help="Resume from paused state")
    sp_run.add_argument("--dry-run", action="store_true", help="Show plan without executing")
    sp_run.add_argument("--mock", action="store_true", help="Use mock API responses")
    sp_run.set_defaults(func=cmd_pipeline_run)

    sp_status = pipe_sub.add_parser("status", help="Show pipeline state")
    sp_status.add_argument("iteration", help="Iteration directory name")
    sp_status.set_defaults(func=cmd_pipeline_status)

    sp_reset = pipe_sub.add_parser("reset", help="Reset a skill and all downstream")
    sp_reset.add_argument("iteration", help="Iteration directory name")
    sp_reset.add_argument("skill", help="Skill name to reset (cascades to downstream)")
    sp_reset.set_defaults(func=cmd_pipeline_reset)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    if args.command == "pipeline" and not getattr(args, "pipeline_command", None):
        sp_pipe.print_help()
        sys.exit(0)

    args.func(args)


if __name__ == "__main__":
    main()
