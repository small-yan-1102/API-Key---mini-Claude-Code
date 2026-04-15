"""多轮对话循环 — 支持 Anthropic Messages API 和 OpenAI Responses API

后端差异：
  Anthropic: client.messages.create + tool_use content blocks
  OpenAI Responses: client.responses.create + function_call output items + previous_response_id 链接

事件系统（W3 Web UI 用）：
  output_handler(event_type, data) 回调，如果未设置则回退到 print()。
  事件类型: text, tool_call, tool_result, ask_user, usage, error, done
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Optional

from .config import HarnessConfig
from .tools.registry import (
    get_tool_definitions,
    get_openai_tool_definitions,
    execute_tool,
    ASK_USER_SENTINEL,
)


class Conversation:
    """管理与 LLM 的多轮对话"""

    def __init__(
        self,
        config: HarnessConfig,
        mock: bool = False,
        ask_user_handler: Optional[Callable] = None,
        output_handler: Optional[Callable[[str, dict], None]] = None,
    ):
        self.config = config
        self.mock = mock
        self.provider = config.provider
        self._ask_user_handler = ask_user_handler
        self._output_handler = output_handler  # Web UI SSE 事件回调

        # Token 用量
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.cache_creation_tokens = 0
        self.cache_read_tokens = 0

        # Mock 状态
        self._mock_turn = 0

        # OpenAI Responses API 状态
        self._previous_response_id: Optional[str] = None

        # Anthropic 消息历史
        self.messages: list[dict[str, Any]] = []

        # 初始化客户端
        if not mock:
            if self.provider == "anthropic":
                import anthropic
                self.client = anthropic.Anthropic(api_key=config.api_key)
            else:
                import openai
                self.client = openai.OpenAI(
                    api_key=config.api_key,
                    base_url=config.base_url or None,
                )

    # ------------------------------------------------------------------
    # 事件发射
    # ------------------------------------------------------------------

    def _emit(self, event_type: str, data: dict) -> None:
        """发射事件：有 handler 就调 handler，否则回退到 print()"""
        if self._output_handler:
            self._output_handler(event_type, data)
        else:
            # CLI 回退：按类型格式化输出
            if event_type == "text":
                print(data.get("content", ""))
            elif event_type == "tool_call":
                args = _format_input(data.get("arguments", {}))
                print(f"\n  >> {data['name']}({args})", file=sys.stderr)
            elif event_type == "tool_result":
                result = data.get("result", "")
                preview = result[:300] + "..." if len(result) > 300 else result
                for line in preview.splitlines()[:5]:
                    print(f"     {line}")
                if result.count("\n") > 5:
                    print(f"     ... ({result.count(chr(10))} lines)")
            elif event_type == "ask_user":
                print(f"\n  [?] {data.get('question', '')}")
            elif event_type == "error":
                print(f"\n[!] {data.get('message', '')}")

    # ------------------------------------------------------------------
    # 公共入口
    # ------------------------------------------------------------------

    def run(
        self,
        system: list[dict[str, Any]],
        user_message: str,
        tools: list[dict] | None = None,
    ) -> str:
        """执行完整对话循环"""
        self._system = system

        try:
            if self.provider == "anthropic" or self.mock:
                return self._run_anthropic_loop(system, user_message, tools)
            else:
                return self._run_responses_loop(system, user_message, tools)
        finally:
            # 对话结束后关闭浏览器会话（如果有）
            self._cleanup_browser()

    # ------------------------------------------------------------------
    # OpenAI Responses API 循环
    # ------------------------------------------------------------------

    def _run_responses_loop(self, system, user_message, tools) -> str:
        """使用 OpenAI Responses API 的对话循环"""

        instructions = "\n\n---\n\n".join(
            b.get("text", "") for b in system if b.get("text")
        )
        oai_tools = tools if tools else get_openai_tool_definitions()

        input_data: list[dict[str, Any]] = [
            {"role": "user", "content": user_message}
        ]

        turn = 0
        max_turns = 50

        while turn < max_turns:
            turn += 1

            kwargs: dict[str, Any] = {
                "model": self.config.model,
                "input": input_data,
                "tools": oai_tools,
                "max_output_tokens": self.config.max_tokens,
            }
            if self._previous_response_id:
                kwargs["previous_response_id"] = self._previous_response_id
            else:
                kwargs["instructions"] = instructions

            response = self.client.responses.create(**kwargs)
            self._previous_response_id = response.id

            if response.usage:
                self.total_input_tokens += response.usage.input_tokens or 0
                self.total_output_tokens += response.usage.output_tokens or 0

            # 解析 output
            function_calls = []
            for item in response.output:
                if item.type == "reasoning":
                    pass  # 推理过程
                elif item.type == "message":
                    for c in item.content:
                        if hasattr(c, "text") and c.text:
                            self._emit("text", {"content": c.text})
                elif item.type == "function_call":
                    function_calls.append(item)

            if not function_calls:
                break

            # 执行工具调用
            input_data = []
            for fc in function_calls:
                tool_name = fc.name
                try:
                    tool_input = json.loads(fc.arguments)
                except (json.JSONDecodeError, TypeError):
                    tool_input = {}
                call_id = fc.call_id

                self._emit("tool_call", {"name": tool_name, "arguments": tool_input})

                if tool_name == "ask_user":
                    result_text = self._handle_ask_user(tool_input.get("question", ""))
                else:
                    result_text = execute_tool(
                        tool_name, tool_input,
                        project_root=str(self.config.target_project),
                    )
                    self._emit("tool_result", {"name": tool_name, "result": result_text})

                input_data.append({
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": result_text,
                })

        if turn >= max_turns:
            self._emit("error", {"message": f"达到最大轮数 ({max_turns})，对话终止"})

        return ""

    # ------------------------------------------------------------------
    # Anthropic Messages API 循环
    # ------------------------------------------------------------------

    def _run_anthropic_loop(self, system, user_message, tools) -> str:
        """使用 Anthropic Messages API 的对话循环"""

        if tools is None:
            tools = get_tool_definitions("anthropic")

        self.messages.append({"role": "user", "content": user_message})

        turn = 0
        max_turns = 50

        while turn < max_turns:
            turn += 1

            if self.mock:
                response = self._mock_api()
                self._process_mock_response(response)
                if not response.get("is_tool_use"):
                    break
                continue

            resp = self.client.messages.create(
                model=self.config.model,
                max_tokens=self.config.max_tokens,
                system=system,
                messages=self.messages,
                tools=tools,
            )
            self._track_anthropic_usage(resp.usage)

            assistant_content = resp.content
            self.messages.append({"role": "assistant", "content": assistant_content})

            tool_uses = []
            for block in assistant_content:
                if block.type == "text":
                    self._emit("text", {"content": block.text})
                elif block.type == "tool_use":
                    tool_uses.append(block)

            if resp.stop_reason == "end_turn" or not tool_uses:
                break

            tool_results = []
            for block in tool_uses:
                self._emit("tool_call", {"name": block.name, "arguments": block.input})

                if block.name == "ask_user":
                    result_text = self._handle_ask_user(block.input.get("question", ""))
                else:
                    result_text = execute_tool(
                        block.name, block.input,
                        project_root=str(self.config.target_project),
                    )
                    self._emit("tool_result", {"name": block.name, "result": result_text})

                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_text,
                })

            self.messages.append({"role": "user", "content": tool_results})

        if turn >= max_turns:
            self._emit("error", {"message": f"达到最大轮数 ({max_turns})，对话终止"})

        return ""

    # ------------------------------------------------------------------
    # ask_user 统一处理
    # ------------------------------------------------------------------

    def _handle_ask_user(self, question: str) -> str:
        """统一处理 ask_user 工具调用"""
        if self._ask_user_handler:
            self._emit("ask_user", {"question": question, "auto": True})
            result = self._ask_user_handler(question)
            return result
        else:
            self._emit("ask_user", {"question": question, "auto": False})
            if not self._output_handler:
                # CLI 模式：等待终端输入
                try:
                    return input("  > ").strip()
                except (EOFError, KeyboardInterrupt):
                    return "(用户取消)"
            else:
                # Web 模式无 ask_user_handler 时兜底
                return "(等待用户输入)"

    # ------------------------------------------------------------------
    # Mock
    # ------------------------------------------------------------------

    def _mock_api(self) -> dict:
        """Mock API 响应"""
        self._mock_turn += 1
        if self._mock_turn == 1:
            return {
                "text": "我来读取 SKILL.md 了解工作流...",
                "tool_calls": [{"id": "m1", "name": "read_file",
                    "arguments": {"path": str(self.config.target_project / "CLAUDE.md"), "limit": 20}}],
                "is_tool_use": True,
            }
        elif self._mock_turn == 2:
            return {
                "text": "让我看看迭代目录...",
                "tool_calls": [{"id": "m2", "name": "glob_files",
                    "arguments": {"pattern": "iterations/*", "path": str(self.config.target_project)}}],
                "is_tool_use": True,
            }
        else:
            return {
                "text": "[Mock] 工作流执行完成。验证通过：tool_use 循环正常。",
                "tool_calls": [], "is_tool_use": False,
            }

    def _process_mock_response(self, response: dict) -> None:
        """处理 mock 响应"""
        text = response.get("text", "")
        if text:
            self._emit("text", {"content": text})
        for tc in response.get("tool_calls", []):
            self._emit("tool_call", {"name": tc["name"], "arguments": tc["arguments"]})
            result = execute_tool(tc["name"], tc["arguments"],
                                  project_root=str(self.config.target_project))
            self._emit("tool_result", {"name": tc["name"], "result": result})

    # ------------------------------------------------------------------
    # Token 统计
    # ------------------------------------------------------------------

    def _track_anthropic_usage(self, usage: Any) -> None:
        """累积 Anthropic token 用量"""
        self.total_input_tokens += usage.input_tokens
        self.total_output_tokens += usage.output_tokens
        if hasattr(usage, "cache_creation_input_tokens"):
            self.cache_creation_tokens += getattr(usage, "cache_creation_input_tokens") or 0
        if hasattr(usage, "cache_read_input_tokens"):
            self.cache_read_tokens += getattr(usage, "cache_read_input_tokens") or 0

    def get_usage_summary(self) -> str:
        """返回 token 用量摘要"""
        parts = [
            f"input={self.total_input_tokens:,}",
            f"output={self.total_output_tokens:,}",
        ]
        if self.cache_creation_tokens:
            parts.append(f"cache_create={self.cache_creation_tokens:,}")
        if self.cache_read_tokens:
            parts.append(f"cache_read={self.cache_read_tokens:,}")
        return "Token: " + "  ".join(parts)

    def get_usage_dict(self) -> dict:
        """返回 token 用量字典（Web API 用）"""
        return {
            "input_tokens": self.total_input_tokens,
            "output_tokens": self.total_output_tokens,
            "cache_creation_tokens": self.cache_creation_tokens,
            "cache_read_tokens": self.cache_read_tokens,
        }

    def _cleanup_browser(self) -> None:
        """对话结束后关闭浏览器会话（如果有活跃的）"""
        from .tools.browser_tool import BrowserSession
        if BrowserSession.is_active():
            BrowserSession.close()


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------

def _format_input(tool_input: dict) -> str:
    """格式化工具输入（截断长值）"""
    parts = []
    for k, v in tool_input.items():
        if isinstance(v, str) and len(v) > 80:
            v_display = v[:77] + "..."
        else:
            v_display = repr(v)
        parts.append(f"{k}={v_display}")
    return ", ".join(parts)
