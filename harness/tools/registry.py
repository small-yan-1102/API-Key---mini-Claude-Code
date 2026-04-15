"""工具注册表：定义 Anthropic tool_use schema 并分发执行"""

from typing import Any

from .file_tools import read_file, write_file, edit_file, glob_files, grep_files
from .shell_tool import shell_exec
from .browser_tool import (
    browser_navigate, browser_click, browser_type,
    browser_screenshot, browser_get_text, browser_wait,
)


# ---------------------------------------------------------------------------
# Anthropic tool_use 格式的工具定义
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "read_file",
        "description": "读取文件内容，返回带行号的文本。支持 offset/limit 分页读取大文件。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件绝对路径"},
                "offset": {"type": "integer", "description": "起始行号（0-based），可选"},
                "limit": {"type": "integer", "description": "读取行数，可选"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "写入文件（完整覆盖）。父目录不存在时自动创建。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件绝对路径"},
                "content": {"type": "string", "description": "要写入的完整内容"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": "精确替换文件中的唯一文本片段。old_string 必须在文件中恰好出现一次。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件绝对路径"},
                "old_string": {"type": "string", "description": "要替换的原始文本（必须唯一匹配）"},
                "new_string": {"type": "string", "description": "替换后的文本"},
            },
            "required": ["path", "old_string", "new_string"],
        },
    },
    {
        "name": "glob_files",
        "description": "使用 glob 模式搜索文件。返回匹配的文件路径列表。",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob 模式，如 '**/*.md' 或 '*.py'"},
                "path": {"type": "string", "description": "搜索根目录（默认项目根目录）"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "grep_files",
        "description": "在文件中搜索正则表达式。返回匹配的文件路径和行内容。",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "正则表达式模式"},
                "path": {"type": "string", "description": "搜索路径（文件或目录）"},
                "include": {"type": "string", "description": "文件过滤 glob，如 '*.py'"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "shell_exec",
        "description": "在 bash -c 中执行 shell 命令。适用于 git、npm 等命令行工具。",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "要执行的 shell 命令"},
                "timeout": {"type": "integer", "description": "超时秒数（默认 120）"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "ask_user",
        "description": "向用户提问并等待回复。用于确认操作、获取缺失参数或请求补充信息。",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "要问用户的问题"},
            },
            "required": ["question"],
        },
    },
    # ── 浏览器工具（W4）──
    {
        "name": "browser_navigate",
        "description": "导航到指定 URL。返回页面标题和最终 URL。",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "目标 URL"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "browser_click",
        "description": "点击页面元素。selector 支持: text=按钮文字, role=button[name=提交], placeholder=xxx, testid=xxx, 或 CSS 选择器。",
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "元素选择器（text=/role=/placeholder=/testid=/CSS）"},
                "timeout": {"type": "integer", "description": "超时毫秒数（默认 10000）"},
            },
            "required": ["selector"],
        },
    },
    {
        "name": "browser_type",
        "description": "在输入框中输入文本。先清空再输入（可配置）。",
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "输入框选择器"},
                "text": {"type": "string", "description": "要输入的文本"},
                "clear": {"type": "boolean", "description": "是否先清空（默认 true）"},
            },
            "required": ["selector", "text"],
        },
    },
    {
        "name": "browser_screenshot",
        "description": "截取当前页面截图。返回保存路径。",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "截图名称（可选，用于命名文件）"},
                "full_page": {"type": "boolean", "description": "是否截取完整页面（默认 false）"},
            },
            "required": [],
        },
    },
    {
        "name": "browser_get_text",
        "description": "获取页面元素的文本内容。",
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "元素选择器"},
                "timeout": {"type": "integer", "description": "超时毫秒数（默认 10000）"},
            },
            "required": ["selector"],
        },
    },
    {
        "name": "browser_wait",
        "description": "等待元素出现或 URL 变化。至少提供 selector 或 url 之一，都不提供则等待网络空闲。",
        "input_schema": {
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "等待出现的元素选择器"},
                "url": {"type": "string", "description": "等待 URL 变为（支持 glob 模式）"},
                "timeout": {"type": "integer", "description": "超时毫秒数（默认 15000）"},
            },
            "required": [],
        },
    },
]


# ---------------------------------------------------------------------------
# 工具执行分发
# ---------------------------------------------------------------------------

# ask_user 的哨兵值，conversation.py 据此做特殊处理
ASK_USER_SENTINEL = "__ASK_USER__"

# 工具名 → 执行函数的映射
_DISPATCH: dict[str, Any] = {
    "read_file": lambda inp, _root: read_file(
        inp["path"], offset=inp.get("offset"), limit=inp.get("limit")
    ),
    "write_file": lambda inp, _root: write_file(inp["path"], inp["content"]),
    "edit_file": lambda inp, _root: edit_file(
        inp["path"], inp["old_string"], inp["new_string"]
    ),
    "glob_files": lambda inp, root: glob_files(
        inp["pattern"], inp.get("path", root)
    ),
    "grep_files": lambda inp, root: grep_files(
        inp["pattern"], inp.get("path", root), inp.get("include")
    ),
    "shell_exec": lambda inp, _root: shell_exec(
        inp["command"], timeout=inp.get("timeout", 120)
    ),
    "ask_user": lambda inp, _root: ASK_USER_SENTINEL,
    # 浏览器工具
    "browser_navigate": lambda inp, _root: browser_navigate(inp["url"]),
    "browser_click": lambda inp, _root: browser_click(
        inp["selector"], timeout=inp.get("timeout", 10000)
    ),
    "browser_type": lambda inp, _root: browser_type(
        inp["selector"], inp["text"], clear=inp.get("clear", True)
    ),
    "browser_screenshot": lambda inp, _root: browser_screenshot(
        name=inp.get("name"), full_page=inp.get("full_page", False)
    ),
    "browser_get_text": lambda inp, _root: browser_get_text(
        inp["selector"], timeout=inp.get("timeout", 10000)
    ),
    "browser_wait": lambda inp, _root: browser_wait(
        selector=inp.get("selector"), url=inp.get("url"), timeout=inp.get("timeout", 15000)
    ),
}


def get_tool_definitions(provider: str = "anthropic") -> list[dict[str, Any]]:
    """返回工具定义，根据 provider 选择格式"""
    if provider == "openai":
        return get_openai_tool_definitions()
    return TOOL_DEFINITIONS


def get_openai_tool_definitions() -> list[dict[str, Any]]:
    """转换为 OpenAI Responses API 工具格式（平铺，不嵌套 function）"""
    openai_tools = []
    for tool in TOOL_DEFINITIONS:
        openai_tools.append({
            "type": "function",
            "name": tool["name"],
            "description": tool["description"],
            "parameters": tool["input_schema"],
        })
    return openai_tools


def execute_tool(name: str, tool_input: dict[str, Any], project_root: str = "") -> str:
    """执行指定工具，返回结果字符串"""
    handler = _DISPATCH.get(name)
    if not handler:
        return f"错误: 未知工具 '{name}'"
    try:
        return handler(tool_input, project_root)
    except Exception as e:
        return f"工具执行错误 [{name}]: {e}"
