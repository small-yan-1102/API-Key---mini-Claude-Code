"""REST + SSE 端点

端点列表：
  GET  /api/skills                    → Skill 列表（按 Pattern/Day 分组）
  GET  /api/iterations                → 迭代目录列表
  GET  /api/pipeline/status/{iter}    → 流水线状态
  POST /api/session/invoke            → 启动单 Skill 执行（SSE 流）
  POST /api/pipeline/run              → 启动 Pipeline 执行（SSE 流）
  POST /api/pipeline/reset            → 重置 Skill
  GET  /api/files/{iter}/{path:path}  → 读取迭代目录文件
"""

from __future__ import annotations

import json
import asyncio
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from harness.config import load_config
from harness.skill_loader import load_skill, list_skills
from harness.prompt_assembler import assemble_system
from harness.conversation import Conversation
from harness.state import (
    PIPELINE_DAYS, GATE_SKILLS, ALL_PIPELINE_SKILLS,
    load_state, save_state, cascade_reset,
)
from harness.pipeline import (
    PipelineRunner, load_iteration_config,
    create_default_config, format_pipeline_status,
)
from harness.phase_engine import pipeline_ask_user_handler

router = APIRouter()


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------

class InvokeRequest(BaseModel):
    """单 Skill 调用请求"""
    skill: str
    message: str = ""
    mock: bool = False


class PipelineRunRequest(BaseModel):
    """Pipeline 运行请求"""
    iteration: str
    day: Optional[str] = None
    resume: bool = False
    mock: bool = False


class PipelineResetRequest(BaseModel):
    """Pipeline 重置请求"""
    iteration: str
    skill: str


# ---------------------------------------------------------------------------
# REST 端点
# ---------------------------------------------------------------------------

@router.get("/skills")
async def get_skills():
    """返回所有 Skill 列表，按 Day 分组"""
    config = load_config()
    skills = list_skills(config)

    # 按 pattern 分组
    result = {"A": [], "B": [], "C": []}
    for s in skills:
        result.setdefault(s.pattern, []).append({
            "name": s.name,
            "pattern": s.pattern,
            "version": s.version,
            "description": s.description,
        })

    # 也按 D1-D5 分组
    pipeline = {}
    for day, skill_names in PIPELINE_DAYS.items():
        pipeline[day] = []
        for name in skill_names:
            is_gate = name in GATE_SKILLS
            pipeline[day].append({"name": name, "gate": is_gate})

    return {"by_pattern": result, "pipeline": pipeline, "total": len(skills)}


@router.get("/iterations")
async def get_iterations():
    """返回迭代目录列表"""
    config = load_config()
    iters_dir = config.target_project / "iterations"
    if not iters_dir.exists():
        return {"iterations": []}

    result = []
    for d in sorted(iters_dir.iterdir()):
        if d.is_dir():
            has_config = (d / "harness-config.yaml").exists()
            has_state = (d / "harness-state.json").exists()
            result.append({
                "name": d.name,
                "has_config": has_config,
                "has_state": has_state,
            })
    return {"iterations": result}


@router.get("/pipeline/status/{iteration}")
async def get_pipeline_status(iteration: str):
    """返回流水线状态"""
    iteration_dir = _resolve_iteration(iteration)
    state = load_state(iteration_dir)
    return {
        "iteration": state.iteration,
        "pipeline_status": state.pipeline_status,
        "current_day": state.current_day,
        "current_skill": state.current_skill,
        "pause_reason": state.pause_reason,
        "resume_from": state.resume_from,
        "skills": state.skills,
    }


@router.post("/pipeline/reset")
async def reset_pipeline(req: PipelineResetRequest):
    """级联重置 Skill"""
    iteration_dir = _resolve_iteration(req.iteration)
    state = load_state(iteration_dir)
    reset_list = cascade_reset(state, req.skill)
    if not reset_list:
        raise HTTPException(404, f"Skill '{req.skill}' not found in pipeline")
    save_state(state, iteration_dir)
    return {"reset": reset_list, "count": len(reset_list)}


@router.get("/files/{iteration}/{path:path}")
async def read_file(iteration: str, path: str):
    """读取迭代目录下的文件"""
    iteration_dir = _resolve_iteration(iteration)
    file_path = iteration_dir / path
    if not file_path.exists():
        raise HTTPException(404, f"File not found: {path}")
    if not file_path.is_file():
        # 目录：列出内容
        items = []
        for p in sorted(file_path.iterdir()):
            items.append({
                "name": p.name,
                "is_dir": p.is_dir(),
                "size": p.stat().st_size if p.is_file() else 0,
            })
        return {"type": "directory", "path": path, "items": items}

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = "(Binary file)"
    return {"type": "file", "path": path, "content": content, "size": len(content)}


# ---------------------------------------------------------------------------
# SSE 端点
# ---------------------------------------------------------------------------

@router.post("/session/invoke")
async def invoke_skill(req: InvokeRequest):
    """启动单 Skill 执行，返回 SSE 流"""
    config = load_config()
    if not req.mock and not config.api_key:
        raise HTTPException(400, "API Key not configured")

    try:
        skill = load_skill(req.skill, config)
    except FileNotFoundError:
        raise HTTPException(404, f"Skill '{req.skill}' not found")

    system = assemble_system(skill, config)
    user_message = req.message or f"请执行 {skill.name} 工作流。"

    async def event_generator():
        """在后台线程中运行 Conversation，通过队列推送事件"""
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()

        def handler(event_type: str, data: dict):
            """同步回调 → 放入异步队列"""
            loop.call_soon_threadsafe(queue.put_nowait, (event_type, data))

        async def run_in_thread():
            conv = Conversation(
                config, mock=req.mock, output_handler=handler,
            )
            await loop.run_in_executor(None, conv.run, system, user_message)
            # 发送 usage 和 done
            loop.call_soon_threadsafe(
                queue.put_nowait, ("usage", conv.get_usage_dict())
            )
            loop.call_soon_threadsafe(queue.put_nowait, ("done", {}))

        task = asyncio.create_task(run_in_thread())

        try:
            while True:
                event_type, data = await queue.get()
                yield f"data: {json.dumps({'type': event_type, **data}, ensure_ascii=False)}\n\n"
                if event_type == "done":
                    break
        except asyncio.CancelledError:
            task.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/pipeline/run")
async def run_pipeline(req: PipelineRunRequest):
    """启动 Pipeline 执行，返回 SSE 流"""
    config = load_config()
    if not req.mock and not config.api_key:
        raise HTTPException(400, "API Key not configured")

    iteration_dir = _resolve_iteration(req.iteration)

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_event_loop()

        def handler(event_type: str, data: dict):
            loop.call_soon_threadsafe(queue.put_nowait, (event_type, data))

        async def run_in_thread():
            runner = PipelineRunner(
                config, iteration_dir,
                mock=req.mock, event_handler=handler,
            )
            await loop.run_in_executor(
                None, runner.run,
                req.day, req.resume, False,  # day, resume, dry_run=False
            )
            loop.call_soon_threadsafe(queue.put_nowait, ("pipeline_complete", {}))
            loop.call_soon_threadsafe(queue.put_nowait, ("done", {}))

        task = asyncio.create_task(run_in_thread())

        try:
            while True:
                event_type, data = await queue.get()
                yield f"data: {json.dumps({'type': event_type, **data}, ensure_ascii=False)}\n\n"
                if event_type == "done":
                    break
        except asyncio.CancelledError:
            task.cancel()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _resolve_iteration(name: str) -> Path:
    """解析迭代目录路径（支持模糊匹配）"""
    config = load_config()
    iters_dir = config.target_project / "iterations"
    exact = iters_dir / name
    if exact.exists():
        return exact

    candidates = list(iters_dir.glob(f"*{name}*"))
    if len(candidates) == 1:
        return candidates[0]
    elif len(candidates) > 1:
        raise HTTPException(400, f"Multiple matches: {[c.name for c in candidates]}")
    else:
        raise HTTPException(404, f"Iteration not found: {name}")
