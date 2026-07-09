from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


class TestHealthEndpoint:
    """健康检查端点测试"""

    def test_health_status(self, client):
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["version"] == "0.1.0"

    def test_health_method_not_allowed(self, client):
        response = client.post("/health")
        assert response.status_code == 405


class TestChatEndpoint:
    """同步聊天端点测试"""

    @patch("app.api.routes.MasterAgent")
    def test_chat_success(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent.run.return_value = {
            "answer": "测试回答",
            "trace": [],
            "trace_summary": "",
        }
        mock_agent_cls.return_value = mock_agent

        response = client.post(
            "/api/v1/chat",
            json={"query": "测试问题", "session_id": "test-123"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["answer"] == "测试回答"
        assert data["session_id"] == "test-123"

    @patch("app.api.routes.MasterAgent")
    def test_chat_auto_session_id(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent.run.return_value = {
            "answer": "回答",
            "trace": [],
            "trace_summary": "",
        }
        mock_agent_cls.return_value = mock_agent

        response = client.post(
            "/api/v1/chat",
            json={"query": "问题"},
        )
        assert response.status_code == 200
        data = response.json()
        assert len(data["session_id"]) > 10  # UUID 格式

    @patch("app.api.routes.MasterAgent")
    def test_chat_invalid_json(self, mock_agent_cls, client):
        response = client.post(
            "/api/v1/chat",
            json={"wrong_field": "value"},
        )
        assert response.status_code == 422  # Validation error

    @patch("app.api.routes.MasterAgent")
    def test_chat_empty_query(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent.run.return_value = {"answer": "", "trace": []}
        mock_agent_cls.return_value = mock_agent
        response = client.post(
            "/api/v1/chat",
            json={"query": ""},
        )
        assert response.status_code == 200


class TestStreamEndpoint:
    """流式聊天端点测试"""

    @patch("app.api.routes.MasterAgent")
    def test_stream_events_structure(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent

        async def mock_stream(query, session_id=""):
            yield {"type": "session", "session_id": "sid-1"}
            yield {"type": "token", "content": "正在"}
            yield {"type": "token", "content": "查询"}
            yield {"type": "tool_call", "tool": "sql_query"}
            yield {"type": "tool_result", "output": "100 条"}
            yield {"type": "done", "answer": "查询完成"}

        mock_agent.astream_events = mock_stream

        response = client.post(
            "/api/v1/chat/stream",
            json={"query": "测试流式", "session_id": "sid-1", "stream": True},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/event-stream; charset=utf-8"

    @patch("app.api.routes.MasterAgent")
    def test_stream_event_types(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent_cls.return_value = mock_agent

        async def mock_stream(query, session_id=""):
            yield {"type": "session", "session_id": "sid-2"}
            yield {"type": "error", "message": "API key 无效"}

        mock_agent.astream_events = mock_stream

        response = client.post(
            "/api/v1/chat/stream",
            json={"query": "test", "session_id": "sid-2"},
        )
        content = response.text
        assert "session" in content
        assert "error" in content
        assert "DONE" in content


class TestSessionEndpoint:
    """会话管理端点测试"""

    @patch("app.api.routes.MasterAgent")
    def test_clear_session(self, mock_agent_cls, client):
        mock_agent = MagicMock()
        mock_agent.run.return_value = {"answer": "ok", "trace": []}
        mock_agent_cls.return_value = mock_agent

        # 先创建一个会话
        client.post("/api/v1/chat", json={"query": "test", "session_id": "clear-test"})

        # 清除会话
        response = client.post(
            "/api/v1/session/clear",
            params={"session_id": "clear-test"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"


class TestSchema:
    """请求/响应模型测试"""

    def test_chat_request_required_fields(self):
        from app.api.schemas import ChatRequest
        req = ChatRequest(query="hello")
        assert req.query == "hello"
        assert req.session_id is None
        assert req.stream is False

    def test_chat_request_all_fields(self):
        from app.api.schemas import ChatRequest
        req = ChatRequest(query="hi", session_id="s1", stream=True)
        assert req.query == "hi"
        assert req.session_id == "s1"
        assert req.stream is True

    def test_chat_response_fields(self):
        from app.api.schemas import ChatResponse
        resp = ChatResponse(answer="回答", session_id="s1")
        assert resp.answer == "回答"
        assert resp.session_id == "s1"
