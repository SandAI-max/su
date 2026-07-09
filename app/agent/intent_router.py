from __future__ import annotations

import math
from collections import Counter
from typing import ClassVar

import numpy as np
from loguru import logger

from app.rag.embedding import EnterpriseEmbedding


# ── BM25（字符级，对中文短文本有效） ───────────────────────────

class BM25:
    """Simple character-level BM25, no external dependencies needed."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus: list[list[str]] = []
        self.avgdl = 0.0
        self.idf: dict[str, float] = {}
        self.doc_freqs: list[Counter] = []

    def fit(self, corpus: list[str]) -> None:
        self.corpus = [list(doc) for doc in corpus]
        self.doc_freqs = [Counter(doc) for doc in self.corpus]
        n = len(self.corpus)
        self.avgdl = sum(len(d) for d in self.corpus) / n if n else 1.0

        all_terms: set[str] = set()
        for doc in self.corpus:
            all_terms.update(doc)

        for term in all_terms:
            df = sum(1 for doc in self.corpus if term in doc)
            self.idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))

    def score(self, query: str, doc_idx: int) -> float:
        query_tokens = list(query)
        doc = self.corpus[doc_idx]
        doc_len = len(doc)
        score = 0.0
        for term in set(query_tokens):
            idf_v = self.idf.get(term)
            if idf_v is None:
                continue
            tf = self.doc_freqs[doc_idx].get(term, 0) / doc_len
            score += idf_v * (tf * (self.k1 + 1)) / (tf + self.k1 * (1 - self.b + self.b * doc_len / self.avgdl))
        return score

    def score_all(self, query: str) -> list[float]:
        return [self.score(query, i) for i in range(len(self.corpus))]


# ── 意图定义 ─────────────────────────────────────────────────

INTENT_DEFINITIONS: dict[str, dict[str, str | list[str]]] = {
    "sql_query": {
        "label": "数据查询",
        "tool": "sql_query",
        "examples": [
            "上个月销售额最高的产品是什么",
            "查询本月用户注册数量",
            "统计最近一周的订单数据",
            "显示所有部署记录",
            "昨天的收入是多少",
            "查询库存低于100的商品",
            "今年第一季度营收",
            "各区域销售排行",
        ],
    },
    "document_search": {
        "label": "文档搜索",
        "tool": "document_search",
        "examples": [
            "数据库死锁怎么处理",
            "如何配置Nginx反向代理",
            "服务器重启步骤是什么",
            "API接口文档怎么看",
            "系统故障处理流程",
            "什么是微服务架构",
            "网络超时怎么排查",
            "docker部署手册",
        ],
    },
    "monitor_api": {
        "label": "监控指标",
        "tool": "monitor_api",
        "examples": [
            "当前CPU使用率是多少",
            "查询最近30分钟的内存使用情况",
            "服务器错误率",
            "查看磁盘使用率",
            "QPS趋势分析",
            "网络流量监控",
            "系统性能指标",
            "线上服务健康状态",
        ],
    },
    "feishu_bot": {
        "label": "飞书通知",
        "tool": "feishu_bot",
        "examples": [
            "发送告警通知到飞书",
            "给运维群发一条消息",
            "通知大家系统维护",
            "发送报告到飞书群",
            "通过飞书提醒所有人",
            "推送到飞书",
        ],
    },
    "general": {
        "label": "通用对话",
        "tool": "",
        "examples": [
            "你好",
            "你是谁",
            "今天天气怎么样",
            "谢谢",
            "再见",
            "你能做什么",
            "早上好",
            "help",
        ],
    },
}


class IntentRouter:
    """Hybrid intent recognition via embedding similarity + BM25.

    For each query, compute:
      - embedding cosine similarity against intent example queries
      - BM25 lexical score against intent example queries
    Combine with configurable weights, return the best-matching intent.
    """

    EMBED_WEIGHT: ClassVar[float] = 0.6
    BM25_WEIGHT: ClassVar[float] = 0.4
    HIGH_CONF_THRESHOLD: ClassVar[float] = 0.75

    def __init__(self) -> None:
        self._embedder = EnterpriseEmbedding()
        self._intents: list[str] = list(INTENT_DEFINITIONS)

        self._ex_queries: list[str] = []
        self._ex_intents: list[str] = []
        self._ex_embs: list[list[float]] = []
        self._bm25: BM25 | None = None

        self._build_index()

    # ── 初始化索引 ────────────────────────────────────────────

    def _build_index(self) -> None:
        for intent, defn in INTENT_DEFINITIONS.items():
            for ex in defn["examples"]:
                self._ex_queries.append(ex)
                self._ex_intents.append(intent)

        self._ex_embs = [self._embedder._get_query_embedding(q) for q in self._ex_queries]

        self._bm25 = BM25()
        self._bm25.fit(self._ex_queries)

        logger.debug("IntentRouter 索引就绪: {} 条示例, {} 个意图", len(self._ex_queries), len(self._intents))

    # ── 分类 ──────────────────────────────────────────────────

    def classify(self, query: str) -> tuple[str, float, dict[str, float]]:
        q_emb = self._embedder._get_query_embedding(query)

        emb_scores: dict[str, float] = {}
        for i, ref_emb in enumerate(self._ex_embs):
            sim = float(np.dot(q_emb, ref_emb) / (np.linalg.norm(q_emb) * np.linalg.norm(ref_emb) + 1e-10))
            intent = self._ex_intents[i]
            if sim > emb_scores.get(intent, 0.0):
                emb_scores[intent] = sim

        bm_raw = self._bm25.score_all(query)
        bm_scores: dict[str, float] = {}
        for i, s in enumerate(bm_raw):
            intent = self._ex_intents[i]
            if s > bm_scores.get(intent, 0.0):
                bm_scores[intent] = s

        bm_max = max(bm_scores.values()) if bm_scores else 1.0
        if bm_max > 0:
            bm_scores = {k: v / bm_max for k, v in bm_scores.items()}

        combined: dict[str, float] = {}
        for intent in self._intents:
            e = emb_scores.get(intent, 0.0)
            b = bm_scores.get(intent, 0.0)
            combined[intent] = self.EMBED_WEIGHT * e + self.BM25_WEIGHT * b

        best = max(combined, key=combined.get)
        return best, combined[best], combined

    def get_intent_hint(self, query: str) -> str:
        intent, conf, _ = self.classify(query)
        label = INTENT_DEFINITIONS[intent]["label"]
        tool = INTENT_DEFINITIONS[intent]["tool"]
        parts = [f"[意图识别] 用户问题分类为「{label}」(置信度 {conf:.0%})"]
        if tool:
            parts.append(f"建议优先调用工具「{tool}」")
        else:
            parts.append("无需调用工具，直接回答即可")
        return "\n".join(parts)
