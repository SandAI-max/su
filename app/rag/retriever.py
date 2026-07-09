from __future__ import annotations

from typing import Any

from llama_index.core import VectorStoreIndex
from llama_index.core.postprocessor import SentenceTransformerRerank
from llama_index.core.retrievers import VectorIndexRetriever
from llama_index.vector_stores.chroma import ChromaVectorStore

from app.rag.chroma_client import ChromaClient
from app.rag.embedding import EnterpriseEmbedding
from app.utils.cache import CACHE_TTL, cache

# 模块级单例：reranker 模型只加载一次
_reranker_instance: SentenceTransformerRerank | None = None


def _get_reranker(top_n: int = 3) -> SentenceTransformerRerank:
    global _reranker_instance
    if _reranker_instance is None:
        _reranker_instance = SentenceTransformerRerank(
            model="BAAI/bge-reranker-large",
            top_n=top_n,
        )
    return _reranker_instance


class DocumentRetriever:
    """文档检索：向量检索 + 重排序"""

    def __init__(
        self,
        collection_name: str = "tech_docs",
        similarity_top_k: int = 10,
        rerank_top_n: int = 3,
    ):
        self.embed_model = EnterpriseEmbedding()
        self.collection = ChromaClient.get_or_create_collection(collection_name)
        self.vector_store = ChromaVectorStore(chroma_collection=self.collection)
        self.index = VectorStoreIndex.from_vector_store(
            vector_store=self.vector_store,
            embed_model=self.embed_model,
        )
        self.similarity_top_k = similarity_top_k
        self.rerank_top_n = rerank_top_n

    def search(self, query: str, **kwargs: Any) -> list[dict]:
        """执行完整检索流程：向量检索 → 重排（带 Redis 缓存）"""
        from app.utils.cache import _md5

        cache_key = _md5(query)
        cached = cache.get("rag", cache_key)
        if cached is not None:
            return cached

        retriever = VectorIndexRetriever(
            index=self.index,
            similarity_top_k=self.similarity_top_k,
        )
        reranker = _get_reranker(top_n=self.rerank_top_n)

        nodes = retriever.retrieve(query)
        nodes = reranker.postprocess_nodes(nodes, query_str=query)

        results = []
        for node in nodes:
            results.append({
                "text": node.node.get_content(),
                "score": node.score,
                "metadata": node.node.metadata,
                "doc_id": node.node.ref_doc_id,
            })

        cache.set("rag", cache_key, results, ttl=CACHE_TTL)
        return results

    def query(self, query: str, **kwargs: Any) -> str:
        """检索并返回摘要文本"""
        results = self.search(query, **kwargs)
        if not results:
            return "未找到相关文档"

        snippets = []
        for i, r in enumerate(results, 1):
            snippets.append(
                f"[{i}] (相关性: {r['score']:.3f})\n{r['text'][:500]}"
            )
        return "\n\n---\n\n".join(snippets)
