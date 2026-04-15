"""Harness 配置管理：API Key、项目路径、模型选择、多 Provider 支持"""

from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass, field


@dataclass
class HarnessConfig:
    """Harness 全局配置"""

    # Provider: "anthropic" 或 "openai" (OpenAI-compatible, 如火山引擎 Ark)
    provider: str = "openai"

    # API 配置
    api_key: str = ""
    base_url: str = ""       # OpenAI-compatible provider 需要，如 https://ark.cn-beijing.volces.com/api/v3
    model: str = ""
    max_tokens: int = 16384

    # 目标项目路径（Skill / rules / iterations 所在地）
    target_project: Path = Path(r"E:\Orange\小五云平台")

    # --- 以下字段在 __post_init__ 中自动派生 ---
    commands_dir: Path = field(init=False)
    claude_skills_dir: Path = field(init=False)
    linscode_skills_dir: Path = field(init=False)
    rules_dir: Path = field(init=False)
    docs_dir: Path = field(init=False)
    secrets_dir: Path = field(init=False)

    def __post_init__(self):
        self.commands_dir = self.target_project / ".claude" / "commands"
        self.claude_skills_dir = self.target_project / ".claude" / "skills"
        self.linscode_skills_dir = self.target_project / "linscode" / "skills"
        self.rules_dir = self.target_project / ".claude" / "rules"
        self.docs_dir = self.target_project / ".claude" / "docs"
        self.secrets_dir = self.target_project / ".claude" / "secrets"


def load_config() -> HarnessConfig:
    """加载配置，优先环境变量，其次 .env 文件"""

    # 尝试从 harness 包同级的 .env 文件加载
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())

    provider = os.environ.get("HARNESS_PROVIDER", "openai")

    # 根据 provider 设置默认值
    if provider == "anthropic":
        default_model = "claude-sonnet-4-20250514"
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        base_url = ""  # Anthropic SDK 不需要
    else:
        # OpenAI-compatible (Ark / DeepSeek / OpenRouter / etc.)
        default_model = os.environ.get("HARNESS_MODEL", "")
        api_key = os.environ.get("OPENAI_API_KEY", "")
        base_url = os.environ.get("OPENAI_BASE_URL", "")

    return HarnessConfig(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=os.environ.get("HARNESS_MODEL", default_model),
        max_tokens=int(os.environ.get("HARNESS_MAX_TOKENS", "16384")),
    )
