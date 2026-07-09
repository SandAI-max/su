from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from loguru import logger


class TraceCallback(BaseCallbackHandler):
    """推理轨迹审计 Callback，记录 Agent 完整的工具调用链路

    适配 LangGraph 回调机制（on_tool_start / on_tool_end），
    支持并行工具调用的 run_id 追踪。
    """

    def __init__(self, session_id: str = ""):
        self.session_id = session_id
        self.steps: list[dict] = []
        self._steps_by_run_id: dict[UUID, dict] = {}

    def on_llm_start(
        self, serialized: dict, prompts: list[str], **kwargs: Any
    ) -> None:
        logger.debug("[LLM Start] prompt={}", prompts[0][:100] if prompts else "")

    def on_llm_end(self, response, **kwargs: Any) -> None:
        content = response.generations[0][0].text if response.generations else ""
        logger.debug("[LLM End] response={}", content[:100])

    def on_tool_start(
        self,
        serialized: dict,
        input_str: str,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        step = {
            "type": "tool_call",
            "tool": serialized.get("name", ""),
            "tool_input": input_str,
        }
        self.steps.append(step)
        self._steps_by_run_id[run_id] = step
        logger.info("[Agent] 调用工具: {} (参数: {})", serialized.get("name", ""), input_str)

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        step = self._steps_by_run_id.pop(run_id, None)
        if step:
            step["observation"] = str(output)[:500]
        logger.info("[Tool] 返回: {}...", str(output)[:200])

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        step = self._steps_by_run_id.pop(run_id, None)
        if step:
            step["observation"] = f"ERROR: {str(error)}"
        logger.error("[Tool] 执行错误: {}", str(error))

    def on_chain_end(self, outputs: dict, **kwargs: Any) -> None:
        # LangGraph 返回 {"messages": [...]}，提取最终回答
        if isinstance(outputs, dict):
            messages = outputs.get("messages", [])
            if messages:
                last = messages[-1]
                final = str(last.content)[:200] if hasattr(last, "content") else str(last)[:200]
            else:
                final = ""
        else:
            final = str(outputs)[:200]
        logger.info("[Agent] 最终回复: {}...", final)

    def on_chain_error(self, error: Exception, **kwargs: Any) -> None:
        logger.error("[Agent] 执行错误: {}", str(error))

    def get_trace(self) -> list[dict]:
        return self.steps

    def get_trace_summary(self) -> str:
        """将推理轨迹转为可读文本"""
        lines = [f"=== 推理轨迹 (session={self.session_id}) ==="]
        for i, step in enumerate(self.steps, 1):
            lines.append(f"\nStep {i}: 调用 {step['tool']}")
            lines.append(f"  参数: {step['tool_input']}")
            obs = step.get("observation", "")
            if obs:
                lines.append(f"  结果: {obs[:300]}")
        return "\n".join(lines)
