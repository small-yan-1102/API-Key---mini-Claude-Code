"""Shell 命令执行工具"""

import subprocess
import os


def shell_exec(command: str, timeout: int = 120) -> str:
    """在 bash -c 中执行命令，返回 stdout + stderr"""
    try:
        result = subprocess.run(
            ["bash", "-c", command],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=os.environ.get("HARNESS_CWD"),
            encoding="utf-8",
            errors="replace",
        )

        parts: list[str] = []
        if result.stdout:
            parts.append(result.stdout)
        if result.stderr:
            parts.append(f"[stderr]\n{result.stderr}")
        if result.returncode != 0:
            parts.append(f"[exit code: {result.returncode}]")

        output = "\n".join(parts) if parts else "(无输出)"

        # 截断过长输出
        if len(output) > 50_000:
            output = output[:50_000] + "\n... (输出截断，共约 {} 字符)".format(len(output))

        return output

    except subprocess.TimeoutExpired:
        return f"错误: 命令超时（{timeout}s）"
    except FileNotFoundError:
        return "错误: bash 不可用，请确认已安装 Git Bash 并加入 PATH"
    except Exception as e:
        return f"错误: {e}"
