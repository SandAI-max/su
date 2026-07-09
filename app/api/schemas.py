from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    query: str = Field(..., description="用户问题")
    session_id: str | None = Field(None, description="会话 ID，为空则自动创建")
    stream: bool = Field(False, description="是否使用流式响应")


class ChatResponse(BaseModel):
    answer: str = Field(..., description="Agent 的回答")
    session_id: str = Field(..., description="会话 ID")
    trace: list[dict[str, Any]] | None = Field(None, description="推理轨迹")


class ErrorResponse(BaseModel):
    error: str = Field(..., description="错误信息")
    detail: str | None = Field(None, description="详细错误描述")
