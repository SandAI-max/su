from __future__ import annotations

from typing import Any

from llama_index.core.embeddings import BaseEmbedding
from sentence_transformers import SentenceTransformer


class EnterpriseEmbedding(BaseEmbedding):
    """本地 HuggingFace 嵌入模型封装"""

    def __init__(self, model_name: str = "BAAI/bge-small-zh-v1.5", **kwargs: Any):
        super().__init__(**kwargs)
        self._model = SentenceTransformer(model_name, trust_remote_code=True)

    @classmethod
    def class_name(cls) -> str:
        return "EnterpriseEmbedding"

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return self._get_query_embedding(query)

    async def _aget_text_embedding(self, text: str) -> list[float]:
        return self._get_text_embedding(text)

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._model.encode(query).tolist()

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._model.encode(text).tolist()

    def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
        return self._model.encode(texts).tolist()
