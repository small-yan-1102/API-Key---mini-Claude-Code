"""Skill 路由解析与加载

三种路由模式：
  Pattern A — Pure HE：只引用 linscode/skills/
  Pattern B — Base + Override：含 "## 加载顺序"，同时引用 linscode 和 .claude/skills
  Pattern C — 项目专属：只引用 .claude/skills/
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

import frontmatter

from .config import HarnessConfig


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass
class SkillInfo:
    """解析后的 Skill 完整信息"""

    name: str
    pattern: str  # "A" | "B" | "C"
    description: str = ""

    # SKILL.md 内容
    skill_content: str = ""
    skill_path: Optional[Path] = None

    # OVERRIDES.md 内容（仅 Pattern B）
    override_content: str = ""
    override_path: Optional[Path] = None

    # 元数据（来自 SKILL.md frontmatter）
    version: str = ""
    triggers: list[str] = field(default_factory=list)

    # Skill 目录路径
    base_skill_dir: Optional[Path] = None      # linscode 下的目录
    project_skill_dir: Optional[Path] = None   # .claude/skills 下的目录

    # 按需加载的文档引用（SKILL.md 中提到的 docs/ 文件）
    referenced_docs: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 路由检测
# ---------------------------------------------------------------------------

def detect_pattern(body: str) -> str:
    """从命令文件正文检测路由模式"""
    has_loading_order = "## 加载顺序" in body
    has_linscode = "linscode/skills/" in body
    has_claude_skills = ".claude/skills/" in body
    has_overrides = "OVERRIDES.md" in body

    if has_loading_order and has_linscode and has_claude_skills and has_overrides:
        return "B"
    elif has_linscode and not has_claude_skills:
        return "A"
    elif has_claude_skills and not has_linscode:
        return "C"
    else:
        # 未能识别时默认 Pure HE
        return "A"


# ---------------------------------------------------------------------------
# 路径提取
# ---------------------------------------------------------------------------

def _extract_linscode_path(body: str) -> Optional[str]:
    """提取 linscode Skill 目录的相对路径（不含 SKILL.md）"""
    # 优先匹配 `linscode/skills/.../SKILL.md`
    m = re.search(r"`(linscode/skills/[^`]+)/SKILL\.md`", body)
    if m:
        return m.group(1)
    # 退而匹配目录路径
    m = re.search(r"`(linscode/skills/iteration/[^`]+)`", body)
    if m:
        return m.group(1)
    return None


def _extract_claude_skills_name(body: str) -> Optional[str]:
    """提取 .claude/skills/ 下的 Skill 名称"""
    m = re.search(r"`\.claude/skills/([^`/]+)", body)
    if m:
        return m.group(1)
    return None


# ---------------------------------------------------------------------------
# 元数据解析
# ---------------------------------------------------------------------------

def _parse_skill_metadata(info: SkillInfo) -> None:
    """从 SKILL.md frontmatter 提取 version / triggers"""
    try:
        post = frontmatter.loads(info.skill_content)
        info.version = str(post.metadata.get("version", ""))
        info.triggers = post.metadata.get("triggers", []) or []
    except Exception:
        pass


def _parse_command_file(raw: str) -> tuple[str, str]:
    """解析命令文件，返回 (description, body)

    python-frontmatter 在 YAML 含特殊字符时可能失败，此处做容错。
    """
    try:
        post = frontmatter.loads(raw)
        return post.metadata.get("description", ""), post.content
    except Exception:
        pass

    # 容错：手动提取 --- 之间的 description 和正文
    description = ""
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            # parts[1] = frontmatter 区域，parts[2] = 正文
            fm_block = parts[1]
            body = parts[2]
            m = re.search(r"description:\s*(.+)", fm_block)
            if m:
                description = m.group(1).strip()
    return description, body


# ---------------------------------------------------------------------------
# 核心 API
# ---------------------------------------------------------------------------

def load_skill(name: str, config: HarnessConfig) -> SkillInfo:
    """加载指定名称的 Skill，返回 SkillInfo"""

    # 1. 读取命令文件
    cmd_file = config.commands_dir / f"{name}.md"
    if not cmd_file.exists():
        raise FileNotFoundError(f"命令文件不存在: {cmd_file}")

    cmd_raw = cmd_file.read_text(encoding="utf-8")
    description, body = _parse_command_file(cmd_raw)

    # 2. 检测路由模式
    pattern = detect_pattern(body)
    info = SkillInfo(name=name, pattern=pattern, description=description)

    # 3. 按模式加载 SKILL.md / OVERRIDES.md
    if pattern == "A":
        _load_pattern_a(info, body, config)

    elif pattern == "B":
        _load_pattern_b(info, body, config)

    elif pattern == "C":
        _load_pattern_c(info, body, config)

    return info


def _load_pattern_a(info: SkillInfo, body: str, config: HarnessConfig) -> None:
    """Pattern A — Pure HE"""
    rel = _extract_linscode_path(body)
    if not rel:
        return
    skill_dir = config.target_project / rel
    info.base_skill_dir = skill_dir
    skill_file = skill_dir / "SKILL.md"
    if skill_file.exists():
        info.skill_path = skill_file
        info.skill_content = skill_file.read_text(encoding="utf-8")
        _parse_skill_metadata(info)


def _load_pattern_b(info: SkillInfo, body: str, config: HarnessConfig) -> None:
    """Pattern B — Base + Override"""
    # Base
    rel = _extract_linscode_path(body)
    if rel:
        skill_dir = config.target_project / rel
        info.base_skill_dir = skill_dir
        skill_file = skill_dir / "SKILL.md"
        if skill_file.exists():
            info.skill_path = skill_file
            info.skill_content = skill_file.read_text(encoding="utf-8")
            _parse_skill_metadata(info)

    # Override
    override_name = _extract_claude_skills_name(body) or info.name
    override_dir = config.claude_skills_dir / override_name
    info.project_skill_dir = override_dir
    override_file = override_dir / "OVERRIDES.md"
    if override_file.exists():
        info.override_path = override_file
        info.override_content = override_file.read_text(encoding="utf-8")


def _load_pattern_c(info: SkillInfo, body: str, config: HarnessConfig) -> None:
    """Pattern C — 项目专属"""
    skill_name = _extract_claude_skills_name(body) or info.name
    skill_dir = config.claude_skills_dir / skill_name
    info.project_skill_dir = skill_dir
    skill_file = skill_dir / "SKILL.md"
    if skill_file.exists():
        info.skill_path = skill_file
        info.skill_content = skill_file.read_text(encoding="utf-8")
        _parse_skill_metadata(info)


def list_skills(config: HarnessConfig) -> list[SkillInfo]:
    """列出所有可用 Skill"""
    skills: list[SkillInfo] = []
    if not config.commands_dir.exists():
        return skills

    for cmd_file in sorted(config.commands_dir.glob("*.md")):
        try:
            skill = load_skill(cmd_file.stem, config)
            skills.append(skill)
        except Exception:
            pass

    return skills
