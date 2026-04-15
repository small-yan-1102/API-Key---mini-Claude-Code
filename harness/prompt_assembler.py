"""Prompt 分层拼装与缓存控制

分层策略：
  Layer 1  rules.md + CLAUDE.md         → cache_control: ephemeral（全局静态）
  Layer 2  SKILL.md (+ OVERRIDES.md)    → cache_control: ephemeral（单 Skill 会话内静态）
  Layer 3  角色指令 + 工具使用说明       → 不缓存
"""

from typing import Any

from .config import HarnessConfig
from .skill_loader import SkillInfo


def assemble_system(
    skill: SkillInfo,
    config: HarnessConfig,
    pipeline_mode: bool = False,
) -> list[dict[str, Any]]:
    """拼装 system prompt，返回 Anthropic API 的 system 参数（content block 列表）"""

    blocks: list[dict[str, Any]] = []

    # ── Layer 1: rules.md + CLAUDE.md ──────────────────────────────
    layer1_parts: list[str] = []

    rules_file = config.rules_dir / "rules.md"
    if rules_file.exists():
        layer1_parts.append(rules_file.read_text(encoding="utf-8"))

    claude_md = config.target_project / "CLAUDE.md"
    if claude_md.exists():
        layer1_parts.append(claude_md.read_text(encoding="utf-8"))

    if layer1_parts:
        blocks.append({
            "type": "text",
            "text": "\n\n---\n\n".join(layer1_parts),
            "cache_control": {"type": "ephemeral"},
        })

    # ── Layer 2: SKILL.md + OVERRIDES.md ──────────────────────────
    layer2_parts: list[str] = []

    if skill.skill_content:
        layer2_parts.append(
            f"# Skill: {skill.name} (Pattern {skill.pattern})\n\n"
            f"{skill.skill_content}"
        )

    if skill.pattern == "B" and skill.override_content:
        layer2_parts.append(
            "# Project Overrides\n\n"
            "> 当 Base 工作流与以下覆盖项冲突时，以覆盖项为准。\n\n"
            f"{skill.override_content}"
        )

    if layer2_parts:
        blocks.append({
            "type": "text",
            "text": "\n\n---\n\n".join(layer2_parts),
            "cache_control": {"type": "ephemeral"},
        })

    # ── Layer 3: 角色指令（不缓存）─────────────────────────────────
    role_text = (
        "## Harness 运行环境\n\n"
        "你是一个 AI Harness，通过工具调用来执行上述 Skill 定义的工作流。\n\n"
        "规则：\n"
        "1. 严格按照 Skill 中定义的阶段（Phase）逐步执行\n"
        "2. 每个阶段完成后简要报告进度\n"
        "3. 当需要用户输入时，调用 ask_user 工具\n"
        "4. 读写文件使用 read_file / write_file / edit_file 工具\n"
        "5. 搜索文件使用 glob_files / grep_files 工具\n"
        "6. 执行命令使用 shell_exec 工具\n"
        "7. assets / references 等大文件不要预先全部读取，按需 read_file\n\n"
        f"目标项目根目录: {config.target_project}\n"
        f"当前操作系统: Windows（shell 命令使用 Unix 语法）"
    )

    if pipeline_mode:
        role_text += (
            "\n\n## Pipeline 模式特殊规则\n\n"
            "本次执行由 Harness Pipeline 自动驱动：\n"
            "1. Phase 0 的所有回答已包含在首条用户消息中，"
            "**不要**调用 ask_user 工具来提问 Phase 0 的问题\n"
            "2. 直接从用户消息中提取 Phase 0 答案作为定向上下文\n"
            "3. 如果执行过程中遇到非 Phase 0 的问题需要用户输入，"
            "仍然可以调用 ask_user\n"
            "4. 执行完毕后将产物写入到指定路径\n"
        )

    blocks.append({"type": "text", "text": role_text})

    return blocks
