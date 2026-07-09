from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage


class WindowMemory:
    """简单的对话窗口记忆，保留最近 k 轮对话"""

    def __init__(self, k: int = 5):
        self.k = k
        self.chat_history: list = []

    def load_memory_variables(self, _: dict | None = None) -> dict[str, list]:
        return {"chat_history": self.chat_history}

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, Any]) -> None:
        self.chat_history.append(HumanMessage(content=inputs.get("input", "")))
        self.chat_history.append(AIMessage(content=outputs.get("output", "")))
        # 只保留最近 k 轮（2 条消息为一轮）
        if len(self.chat_history) > self.k * 2:
            self.chat_history = self.chat_history[-(self.k * 2):]

    def clear(self) -> None:
        self.chat_history.clear()


def build_memory(k: int = 5) -> WindowMemory:
    return WindowMemory(k=k)
