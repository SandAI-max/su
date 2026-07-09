from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from loguru import logger

from app.agent.master_agent import MasterAgent
from app.api.schemas import ChatRequest, ChatResponse, ErrorResponse
from app.utils.database import (
    delete_conversations,
    delete_session,
    pin_session,
    query_conversations,
    query_sessions,
    rename_session,
)

router = APIRouter(prefix="/api/v1")

# 会话管理器：session_id -> MasterAgent
_session_store: dict[str, MasterAgent] = {}


def _get_agent(session_id: str | None = None) -> tuple[str, MasterAgent]:
    """获取或创建会话对应的 Agent 实例"""
    if not session_id or session_id not in _session_store:
        sid = session_id or str(uuid.uuid4())
        _session_store[sid] = MasterAgent(session_id=sid)
        logger.info("创建新会话: {}", sid)
        return sid, _session_store[sid]
    return session_id, _session_store[session_id]


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """同步聊天接口：发送问题并获取完整回答"""
    session_id, agent = _get_agent(request.session_id)
    result = agent.run(request.query, session_id=session_id)
    return ChatResponse(
        answer=result["answer"],
        session_id=session_id,
        trace=result.get("trace"),
    )


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    """流式聊天接口：通过 SSE 协议流式返回事件"""
    session_id, agent = _get_agent(request.session_id)

    async def event_generator():
        # 发送会话信息
        yield f"data: {json.dumps({'type': 'session', 'session_id': session_id})}\n\n"

        # 流式 Agent 执行
        async for event in agent.astream_events(request.query, session_id=session_id):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/session/clear")
async def clear_session(session_id: str | None = None):
    """清除会话记忆和对话记录"""
    if not session_id:
        return {"status": "ok", "message": "未指定 session_id，无操作"}

    # 清除内存中的 Agent 记忆
    if session_id in _session_store:
        _session_store[session_id].reset_memory()
        del _session_store[session_id]

    # 删除数据库中的对话记录
    delete_conversations(session_id)

    return {"status": "ok", "message": f"会话 {session_id} 已完全清除"}


@router.delete("/sessions/{session_id}")
async def remove_session(session_id: str):
    """删除整个会话"""
    ok = delete_session(session_id)
    if session_id in _session_store:
        _session_store[session_id].reset_memory()
        del _session_store[session_id]
    return {"status": "ok" if ok else "error"}


@router.patch("/sessions/{session_id}/pin")
async def toggle_pin(session_id: str, pinned: bool = Query(...)):
    """切换会话置顶状态"""
    ok = pin_session(session_id, pinned)
    return {"status": "ok" if ok else "error"}


@router.patch("/sessions/{session_id}/rename")
async def rename_session_title(session_id: str, title: str = Query(..., min_length=1, max_length=255)):
    """重命名会话标题"""
    ok = rename_session(session_id, title)
    return {"status": "ok" if ok else "error"}


@router.get("/conversations/sessions")
async def get_sessions(
    limit: int = Query(50, description="返回条数"),
    offset: int = Query(0, description="偏移量"),
):
    """查询所有会话列表"""
    return {"data": query_sessions(limit=limit, offset=offset)}


@router.get("/conversations")
async def get_conversations(
    session_id: str | None = Query(None, description="按会话ID筛选"),
    limit: int = Query(20, description="返回条数"),
    offset: int = Query(0, description="偏移量"),
):
    """查询对话历史"""
    return {
        "data": query_conversations(session_id=session_id, limit=limit, offset=offset),
        "total": len(query_conversations(session_id=session_id, limit=999999)),
    }
