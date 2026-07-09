from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.agent.callbacks import TraceCallback
from app.agent.master_agent import MasterAgent
from app.agent.memory import build_memory


class TestMemory:
    """记忆管理测试"""

    def test_build_memory_default(self):
        mem = build_memory()
        assert mem is not None
        assert mem.k == 5

    def test_build_memory_custom_k(self):
        mem = build_memory(k=3)
        assert mem.k == 3

    def test_save_and_load(self):
        mem = build_memory(k=2)
        mem.save_context({"input": "你好"}, {"output": "你好！有什么可以帮助你的？"})
        mem.save_context({"input": "查询数据"}, {"output": "好的，正在查询"})
        loaded = mem.load_memory_variables({})
        assert len(loaded.get("chat_history", [])) == 4  # 2 轮 = 4 条消息


class TestTraceCallback:
    """推理轨迹回调测试"""

    def test_callback_initialization(self):
        cb = TraceCallback(session_id="test-session")
        assert cb.session_id == "test-session"
        assert cb.steps == []

    def test_on_tool_start(self):
        cb = TraceCallback()
        run_id = uuid4()
        cb.on_tool_start(
            serialized={"name": "sql_query"},
            input_str="SELECT * FROM users",
            run_id=run_id,
        )
        assert len(cb.steps) == 1
        assert cb.steps[0]["tool"] == "sql_query"
        assert cb.steps[0]["tool_input"] == "SELECT * FROM users"
        assert cb.steps[0]["type"] == "tool_call"

    def test_on_tool_end(self):
        cb = TraceCallback()
        run_id = uuid4()
        cb.on_tool_start(
            serialized={"name": "test_tool"},
            input_str="arg",
            run_id=run_id,
        )
        cb.on_tool_end("查询结果: 100 条记录", run_id=run_id)
        assert cb.steps[-1]["observation"] == "查询结果: 100 条记录"

    def test_on_tool_error(self):
        cb = TraceCallback()
        run_id = uuid4()
        cb.on_tool_start(
            serialized={"name": "test_tool"},
            input_str="arg",
            run_id=run_id,
        )
        cb.on_tool_error(Exception("连接超时"), run_id=run_id)
        assert "ERROR" in cb.steps[-1]["observation"]

    def test_get_trace_summary(self):
        cb = TraceCallback(session_id="s1")
        run_id = uuid4()
        cb.on_tool_start(
            serialized={"name": "test_tool"},
            input_str="arg",
            run_id=run_id,
        )
        cb.on_tool_end("结果", run_id=run_id)
        summary = cb.get_trace_summary()
        assert "test_tool" in summary
        assert "s1" in summary


class TestMasterAgent:
    """主控 Agent 测试"""

    def test_agent_initialization(self):
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            assert len(agent.tools) == 4
            assert agent.archive == []
            assert agent.max_rounds == 5
            assert agent.summary == ""
            assert agent.compressed_until == 0
            tool_names = [t.name for t in agent.tools]
            assert "sql_query" in tool_names
            assert "document_search" in tool_names
            assert "monitor_api" in tool_names
            assert "feishu_bot" in tool_names

    def test_reset_memory(self):
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive.append({"query": "q1", "answer": "a1"})
            agent.archive.append({"query": "q2", "answer": "a2"})
            agent.summary = "some summary"
            agent.compressed_until = 2
            agent.reset_memory()
            assert agent.archive == []
            assert agent.summary == ""
            assert agent.compressed_until == 0

    def test_build_context_no_compression(self):
        """archive <= 5 轮时全部展开"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive = [
                {"query": "q1", "answer": "a1"},
                {"query": "q2", "answer": "a2"},
            ]
            ctx = agent._build_context("q3")
            # 2 轮 (4 条 H/A) + 当前 query = 5 条
            assert len(ctx) == 5
            assert ctx[0].content == "q1"
            assert ctx[-1].content == "q3"

    def test_build_context_with_summary(self):
        """archive > 5 时有摘要时注入 SystemMessage"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive = [
                {"query": f"q{i}", "answer": f"a{i}"} for i in range(7)
            ]
            agent.summary = "这是摘要"
            agent.compressed_until = 2
            ctx = agent._build_context("new_q")
            # [SystemMessage(摘要)] + 4轮 (8条 H/A) + current = 10 条
            assert len(ctx) == 10
            assert ctx[0].type == "system"
            assert "摘要" in ctx[0].content
            assert ctx[-1].content == "new_q"

    def test_build_context_no_summary_fallback(self):
        """archive > 5 但无摘要时降级为只保留最近 (max_rounds-1) 轮"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive = [
                {"query": f"q{i}", "answer": f"a{i}"} for i in range(7)
            ]
            # summary 为空，compressed_until = 0
            ctx = agent._build_context("new_q")
            # 无 SystemMessage + 4轮 (8条 H/A) + current = 9 条
            assert len(ctx) == 9
            # 第一条是 q3 (第 4 轮)，跳过了 q0, q1, q2
            assert ctx[0].content == "q3"
            assert ctx[-1].content == "new_q"

    def test_trigger_summarize_skips_when_not_needed(self):
        """archive <= 5 时不触发后台摘要"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive = [{"query": "q", "answer": "a"} for _ in range(3)]
            with patch.object(agent, "_summarize_background") as mock:
                agent._trigger_summarize()
                mock.assert_not_called()

    def test_trigger_summarize_skips_when_already_compressed(self):
        """compressed_until 已覆盖需要压缩的范围时跳过"""
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            agent = MasterAgent()
            agent.archive = [{"query": "q", "answer": "a"} for _ in range(8)]
            agent.compressed_until = 3  # 已经压缩了前 3 轮
            with patch.object(agent, "_summarize_background") as mock:
                agent._trigger_summarize()
                mock.assert_not_called()

    @patch("app.agent.master_agent.create_agent")
    def test_run_handles_llm_error(self, mock_create_agent):
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "test-key"}):
            mock_agent = MagicMock()
            mock_agent.invoke.side_effect = Exception("API 调用失败")
            mock_create_agent.return_value = mock_agent
            agent = MasterAgent()
            result = agent.run("测试问题")
            assert "error" in result["answer"].lower() or "抱歉" in result["answer"]
