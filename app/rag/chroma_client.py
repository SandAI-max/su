from __future__ import annotations

import chromadb
from chromadb import PersistentClient

from app.config import settings


class ChromaClient:
    """ChromaDB 持久化客户端单例"""

    _instance: PersistentClient | None = None

    @classmethod
    def get_instance(cls) -> PersistentClient:
        if cls._instance is None:
            cls._instance = chromadb.PersistentClient(
                path="./data/chroma_db",
                settings=chromadb.config.Settings(
                    anonymized_telemetry=False,
                    allow_reset=True,
                ),
            )
        return cls._instance

    @classmethod
    def get_or_create_collection(cls, name: str = "tech_docs"):
        client = cls.get_instance()
        return client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )

    @classmethod
    def reset(cls):
        if cls._instance is not None:
            cls._instance.reset()
            cls._instance = None
