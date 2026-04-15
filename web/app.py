"""FastAPI 应用入口

启动：
  python -m web.app                  → http://localhost:8000
  uvicorn web.app:app --reload       → 开发模式
"""

from __future__ import annotations

import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .routes import router

app = FastAPI(title="Mini Claude Code Harness", version="0.1.0")

# 静态文件
static_dir = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

# API 路由
app.include_router(router, prefix="/api")


# 根路径重定向到前端
@app.get("/")
async def root():
    """重定向到前端页面"""
    from fastapi.responses import FileResponse
    return FileResponse(str(static_dir / "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("web.app:app", host="0.0.0.0", port=8000, reload=True)
