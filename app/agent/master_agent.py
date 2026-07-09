from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncGenerator

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from loguru import logger

import numpy as np
from numpy.linalg import norm

from app.agent.callbacks import TraceCallback
from app.agent.intent_router import IntentRouter
from app.config import settings
from app.tools.doc_retriever import doc_tool
from app.tools.external_tools import feishu_tool, monitor_tool
from app.tools.sql_tool import sql_tool
from app.utils.cache import CACHE_TTL, _md5, cache
from app.utils.database import query_conversations, save_conversation

# ── 语义缓存（embedding 相似度匹配） ─────────────────────────

_sem_embedder = None

def _get_sem_embedder():
    global _sem_embedder
    if _sem_embedder is None:
        from app.rag.embedding import EnterpriseEmbedding
        _sem_embedder = EnterpriseEmbedding()
    return _sem_embedder

def _cosine_sim(a: list[float], b: list[float]) -> float:
    a_np = np.array(a, dtype=np.float32)
    b_np = np.array(b, dtype=np.float32)
    return float(np.dot(a_np, b_np) / (norm(a_np) * norm(b_np) + 1e-10))

SYSTEM_PROMPT = f"""你是一个企业级智能决策助手，负责分析用户问题并协调多个工具获取信息。
当前日期是 {time.strftime("%Y-%m-%d")}，不要认为当前年份的未来日期。

## 可用工具
1. **sql_query**：查询数据库中的业务数据，如销售报表、用户统计、部署记录等
2. **document_search**：搜索内部技术文档、故障备忘录、FAQ、产品手册等
3. **monitor_api**：查询监控系统指标，如 CPU 使用率、错误率、内存使用率、QPS
4. **feishu_bot**：通过飞书机器人发送消息

## 工作流程
1. 分析用户问题，确定需要哪些信息
2. 按依赖关系依次调用工具（可并行调用无依赖的工具）
3. 综合所有工具返回的信息，给出结构化回答
4. 最终答案必须引用信息来源（SQL 结果 / 文档片段 / API 数据）

## 异常处理
- 如果某个工具返回错误，尝试用其他工具获取替代信息
- 如果某个工具返回空结果，说明缺少相关信息，不要猜测
- 所有工具调用失败后，告知用户当前无法获取该信息

## 输出格式要求
- 对于分析类问题，请给出：现象描述、可能原因、建议操作、预防措施
- 对于数据查询类问题，请直接返回查询结果并附上简单解读
"""

SUMMARY_PROMPT = "请将以下多轮对话压缩为 3-5 句中文摘要，保留关键决策、结论和重要数据。不要添加没有依据的信息。"


class MasterAgent:
    """主控 Agent — 手动管理对话存档 + 异步后台摘要压缩"""

    def __init__(self, session_id: str = "", verbose: bool = False):
        self.llm = ChatOpenAI(
            model="deepseek-v4-flash",
            temperature=0,
            api_key=settings.dashscope_api_key,
            base_url="https://api.deepseek.com",
        )
        self.tools = [sql_tool, doc_tool, monitor_tool, feishu_tool]
        self.verbose = verbose
        self._intent_router = IntentRouter()

        self.max_rounds = 5
        self.archive: list[dict[str, str]] = []
        self.summary: str = ""
        self.compressed_until: int = 0

        if session_id:
            self._load_archive(session_id)

        self.agent = create_agent(
            model=self.llm,
            tools=self.tools,
            system_prompt=SYSTEM_PROMPT,
        )

    # ── 存档恢复 ──────────────────────────────────────────────

    def _load_archive(self, session_id: str) -> None:
        """从 MySQL 加载该会话的历史对话到 archive"""
        try:
            rows = query_conversations(session_id=session_id, limit=999999)
            rows.reverse()
            self.archive = [
                {"query": r["query"], "answer": r["answer"]}
                for r in rows if r.get("query") and r.get("answer")
            ]
            logger.info("已从数据库恢复会话 {} 的 {} 轮对话", session_id, len(self.archive))
        except Exception as e:
            logger.error("恢复对话历史失败: {}", e)

    # ── 上下文构建 ────────────────────────────────────────────

    def _build_context(self, query: str, intent_hint: str = "") -> list:
        """根据压缩规则构建传给 Agent 的消息列表"""
        messages: list = []

        if intent_hint:
            messages.append(SystemMessage(content=intent_hint))

        if len(self.archive) <= self.max_rounds:
            for entry in self.archive:
                messages.append(HumanMessage(content=entry["query"]))
                messages.append(AIMessage(content=entry["answer"]))
        else:
            if self.summary:
                messages.append(SystemMessage(content=f"以下是对之前对话的摘要：\n{self.summary}"))

            recent = self.archive[-(self.max_rounds - 1):]
            for entry in recent:
                messages.append(HumanMessage(content=entry["query"]))
                messages.append(AIMessage(content=entry["answer"]))

        messages.append(HumanMessage(content=query))
        return messages

    # ── 后台异步摘要 ──────────────────────────────────────────

    async def _summarize_background(self) -> None:
        """后台异步：将 archive 中未被压缩的旧轮压缩为摘要"""
        try:
            if self.compressed_until >= len(self.archive) - self.max_rounds:
                return

            old = self.archive[self.compressed_until: len(self.archive) - self.max_rounds]

            msgs: list = [SystemMessage(content=SUMMARY_PROMPT)]
            for entry in old:
                msgs.append(HumanMessage(content=entry["query"]))
                msgs.append(AIMessage(content=entry["answer"]))

            response = await self.llm.ainvoke(msgs, max_tokens=256)
            new_summary = response.content.strip()

            if self.summary:
                self.summary = f"{self.summary}\n{new_summary}"
            else:
                self.summary = new_summary

            self.compressed_until = len(self.archive) - self.max_rounds
            logger.info("后台摘要完成: 压缩了 {} 轮对话", len(old))
        except Exception as e:
            logger.error("后台摘要失败: {}", e)

    def _trigger_summarize(self) -> None:
        """检查是否需要触发后台异步摘要"""
        if len(self.archive) > self.max_rounds and self.compressed_until < len(self.archive) - self.max_rounds:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    loop.create_task(self._summarize_background())
                else:
                    logger.warning("后台摘要: 事件循环未运行")
            except RuntimeError:
                logger.warning("后台摘要: 无法获取事件循环")

    # ── 主入口 ────────────────────────────────────────────────

    def _is_cacheable_trace(self, tools_used: list[dict]) -> bool:
        """判断 Agent 的调用轨迹是否可缓存（仅文档搜索或无工具调用）"""
        if not tools_used:
            return True
        return all(t.get("tool") == "document_search" for t in tools_used)

    # ── 语义缓存（embedding 近似匹配） ────────────────────────

    SEM_CACHE_THRESHOLD = 0.85

    def _semantic_cache_lookup(self, query: str) -> dict | None:
        """扫描语义缓存，找余弦相似度超过阈值的近似问题"""
        try:
            q_emb = _get_sem_embedder()._get_query_embedding(query)
            keys = cache.scan("llm_sem")
            best_sim = 0.0
            best_key = None
            for k in keys:
                raw = cache.raw_get(k)
                if raw is None:
                    continue
                entry = json.loads(raw)
                sim = _cosine_sim(q_emb, entry["embedding"])
                if sim > self.SEM_CACHE_THRESHOLD and sim > best_sim:
                    best_sim = sim
                    best_key = entry["exact_key"]
            if best_key is not None:
                result = cache.get("llm", best_key)
                if result is not None:
                    logger.info("语义缓存命中: query={}, 匹配key={}, 相似度={:.4f}", query[:50], best_key, best_sim)
                    return result
        except Exception as e:
            logger.warning("语义缓存查找失败: {}", e)
        return None

    def _semantic_cache_store(self, query: str, exact_key: str) -> None:
        """将 query 的 embedding 存入语义索引"""
        try:
            emb = _get_sem_embedder()._get_query_embedding(query)
            sem_key = f"llm_sem:{_md5(query.strip().lower())}"
            cache._client.setex(
                sem_key, CACHE_TTL,
                json.dumps({"embedding": emb, "exact_key": exact_key, "query": query}, ensure_ascii=False),
            )
        except Exception as e:
            logger.warning("语义缓存写入失败: {}", e)

    def run(
        self,
        query: str,
        session_id: str = "",
        callbacks: list | None = None,
    ) -> dict[str, Any]:
        """执行完整的 Agent 推理循环

        Args:
            query: 用户问题
            session_id: 会话 ID
            callbacks: 外部回调（可选）

        Returns:
            {"answer": "...", "trace": [...]}
        """
        # ── LLM 缓存命中检查（精确 + 语义） ─────────────────────
        llm_cache_key = _md5(query.strip().lower())
        cached = cache.get("llm", llm_cache_key)
        if cached is not None:
            logger.info("LLM 缓存命中: query={}", query[:50])
            return cached

        cached = self._semantic_cache_lookup(query)
        if cached is not None:
            return cached

        intent_hint = self._intent_router.get_intent_hint(query)
        logger.info("意图识别: {}", intent_hint)

        trace_cb = TraceCallback(session_id=session_id)
        all_callbacks = callbacks or []
        all_callbacks.append(trace_cb)

        start_time = time.time()
        ctx = self._build_context(query, intent_hint=intent_hint)

        try:
            result = self.agent.invoke(
                {"messages": ctx},
                config={"callbacks": all_callbacks, "run_name": f"session_{session_id}"},
            )

            response = ""
            if isinstance(result, dict) and "messages" in result:
                for msg in reversed(result["messages"]):
                    if isinstance(msg, AIMessage) and msg.content:
                        response = msg.content
                        break

            self.archive.append({"query": query, "answer": response})
            elapsed = int((time.time() - start_time) * 1000)
            tools_used = trace_cb.get_trace()

            # ── 写入 LLM 缓存（仅纯文档查询/无工具调用时） ──────
            if self._is_cacheable_trace(tools_used):
                cache.set(
                    "llm", llm_cache_key,
                    {
                        "answer": response,
                        "trace": tools_used,
                        "trace_summary": trace_cb.get_trace_summary(),
                    },
                    ttl=CACHE_TTL,
                )
                self._semantic_cache_store(query, llm_cache_key)
                logger.info("LLM 响应已缓存: query={}", query[:50])

            save_conversation(
                session_id=session_id,
                query=query,
                answer=response,
                tools_used=tools_used,
                execution_time=elapsed,
            )

            logger.info("Agent 完成: session={}, query={}, 耗时={}ms", session_id, query[:50], elapsed)
            self._trigger_summarize()

            return {
                "answer": response,
                "trace": tools_used,
                "trace_summary": trace_cb.get_trace_summary(),
            }

        except Exception as e:
            elapsed = int((time.time() - start_time) * 1000)
            error_msg = f"抱歉，处理您的请求时出现错误：{str(e)}"
            save_conversation(
                session_id=session_id,
                query=query,
                answer=error_msg,
                execution_time=elapsed,
            )
            logger.error("Agent 执行失败: {}", str(e))
            return {
                "answer": error_msg,
                "trace": trace_cb.get_trace(),
                "trace_summary": trace_cb.get_trace_summary(),
            }

    async def astream_events(
        self,
        query: str,
        session_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        """异步流式 Agent 执行，逐个事件产出

        Yields:
            {"type": "token", "content": "..."}
            {"type": "tool_call", "tool": "...", "input": "..."}
            {"type": "tool_result", "tool": "...", "output": "..."}
            {"type": "done", "answer": "..."}
            {"type": "error", "message": "..."}
        """
        llm_cache_key = _md5(query.strip().lower())
        cached = cache.get("llm", llm_cache_key)
        if cached is not None:
            logger.info("LLM 缓存命中（流式）: query={}", query[:50])
            answer = cached["answer"]
            chunk_size = 4
            for i in range(0, len(answer), chunk_size):
                yield {"type": "token", "content": answer[i:i + chunk_size]}
                await asyncio.sleep(0)
            yield {"type": "done", "answer": answer}
            return

        cached = self._semantic_cache_lookup(query)
        if cached is not None:
            answer = cached["answer"]
            chunk_size = 4
            for i in range(0, len(answer), chunk_size):
                yield {"type": "token", "content": answer[i:i + chunk_size]}
                await asyncio.sleep(0)
            yield {"type": "done", "answer": answer}
            return

        intent_hint = self._intent_router.get_intent_hint(query)
        logger.info("意图识别: {}", intent_hint)

        ctx = self._build_context(query, intent_hint=intent_hint)
        full_answer = ""
        tools_used: list[dict] = []
        start_time = time.time()
        try:
            async for event in self.agent.astream_events(
                {"messages": ctx},
                version="v2",
            ):
                kind = event["event"]

                if kind == "on_chat_model_stream":
                    chunk = event["data"].get("chunk")
                    if chunk and hasattr(chunk, "content") and chunk.content:
                        content = chunk.content
                        full_answer += content
                        yield {"type": "token", "content": content}

                elif kind == "on_tool_start":
                    tools_used.append({"tool": event.get("name", ""), "tool_input": str(event.get("data", {}).get("input", ""))})
                    yield {
                        "type": "tool_call",
                        "tool": event.get("name", ""),
                        "input": str(event.get("data", {}).get("input", "")),
                    }

                elif kind == "on_tool_end":
                    output = event["data"].get("output", "")
                    yield {
                        "type": "tool_result",
                        "output": str(output)[:300],
                    }

            self.archive.append({"query": query, "answer": full_answer})
            elapsed = int((time.time() - start_time) * 1000)

            # ── 写入 LLM 缓存 ────────────────────────────────────
            if self._is_cacheable_trace(tools_used):
                cache.set("llm", llm_cache_key, {"answer": full_answer, "trace": tools_used}, ttl=CACHE_TTL)
                self._semantic_cache_store(query, llm_cache_key)
                logger.info("LLM 响应已缓存（流式）: query={}", query[:50])

            save_conversation(
                session_id=session_id,
                query=query,
                answer=full_answer,
                execution_time=elapsed,
            )
            logger.info("Agent 流式完成: session={}, query={}, 耗时={}ms", session_id, query[:50], elapsed)

            asyncio.create_task(self._summarize_background())

            yield {"type": "done", "answer": full_answer}

        except Exception as e:
            elapsed = int((time.time() - start_time) * 1000)
            save_conversation(
                session_id=session_id,
                query=query,
                answer=f"错误：{str(e)}",
                execution_time=elapsed,
            )
            logger.error("Agent 流式执行失败: {}", str(e))
            yield {"type": "error", "message": str(e)}

    def reset_memory(self):
        """重置对话记忆（清空存档和摘要缓存，不清 DB）"""
        self.archive.clear()
        self.summary = ""
        self.compressed_until = 0
        logger.info("对话记忆已重置")
