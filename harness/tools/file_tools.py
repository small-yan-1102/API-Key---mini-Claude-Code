"""文件操作工具：read / write / edit / glob / grep"""

import re
from pathlib import Path


def read_file(path: str, offset: int = None, limit: int = None) -> str:
    """读取文件内容，返回带行号的文本（cat -n 格式）"""
    p = Path(path)
    if not p.exists():
        return f"错误: 文件不存在 -- {path}"
    if not p.is_file():
        return f"错误: 路径不是文件 -- {path}"

    try:
        content = p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = p.read_text(encoding="utf-8", errors="replace")

    lines = content.splitlines()

    start = offset or 0
    end = (start + limit) if limit else len(lines)
    selected = lines[start:end]

    numbered = [f"{i}\t{line}" for i, line in enumerate(selected, start=start + 1)]
    return "\n".join(numbered) if numbered else "(空文件)"


def write_file(path: str, content: str) -> str:
    """写入文件（完整覆盖）"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"已写入 {path}（{len(content)} 字符）"


def edit_file(path: str, old_string: str, new_string: str) -> str:
    """精确替换文件中的唯一文本片段"""
    p = Path(path)
    if not p.exists():
        return f"错误: 文件不存在 -- {path}"

    content = p.read_text(encoding="utf-8")
    count = content.count(old_string)

    if count == 0:
        return "错误: 未找到匹配文本"
    if count > 1:
        return f"错误: 找到 {count} 处匹配，需要唯一匹配。请提供更多上下文。"

    new_content = content.replace(old_string, new_string, 1)
    p.write_text(new_content, encoding="utf-8")
    return f"已替换 1 处（{path}）"


def glob_files(pattern: str, path: str = ".") -> str:
    """使用 glob 模式搜索文件，返回匹配路径列表"""
    base = Path(path)
    if not base.exists():
        return f"错误: 路径不存在 -- {path}"

    matches = sorted(base.glob(pattern))

    if not matches:
        return "未找到匹配文件"

    if len(matches) > 200:
        result = [str(m) for m in matches[:200]]
        result.append(f"... 共 {len(matches)} 个结果（仅显示前 200 个）")
    else:
        result = [str(m) for m in matches]

    return "\n".join(result)


def grep_files(pattern: str, path: str = ".", include: str = None) -> str:
    """在文件中搜索正则表达式，返回匹配行"""
    base = Path(path)
    if not base.exists():
        return f"错误: 路径不存在 -- {path}"

    try:
        regex = re.compile(pattern)
    except re.error as e:
        return f"错误: 无效正则表达式 -- {e}"

    # 确定搜索文件集合
    if base.is_file():
        files = [base]
    else:
        glob_pattern = include or "**/*"
        files = [f for f in base.glob(glob_pattern) if f.is_file()]

    results: list[str] = []
    max_results = 100

    for f in files:
        try:
            content = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        for i, line in enumerate(content.splitlines(), 1):
            if regex.search(line):
                results.append(f"{f}:{i}: {line.rstrip()}")
                if len(results) >= max_results:
                    results.append(f"... 结果截断（超过 {max_results} 条）")
                    return "\n".join(results)

    return "\n".join(results) if results else "未找到匹配"
