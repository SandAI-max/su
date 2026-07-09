from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.rag.chroma_client import ChromaClient
from app.rag.embedding import EnterpriseEmbedding
from app.rag.loader import DocumentLoader
from app.tools.doc_retriever import doc_tool


class TestChromaClient:
    """ChromaDB 客户端测试"""

    def test_get_instance(self):
        client = ChromaClient.get_instance()
        assert client is not None

    def test_get_or_create_collection(self):
        collection = ChromaClient.get_or_create_collection("test_collection")
        assert collection is not None
        assert collection.name == "test_collection"

    def test_collection_has_cosine_metric(self, monkeypatch):
        collection = ChromaClient.get_or_create_collection("metric_test")
        assert collection.metadata.get("hnsw:space") == "cosine"


class TestDocumentLoader:
    """文档加载器测试"""

    def test_splitter_default_params(self):
        loader = DocumentLoader()
        assert loader.splitter is not None
        assert loader.splitter.chunk_size == 512
        assert loader.splitter.chunk_overlap == 50

    def test_splitter_custom_params(self):
        loader = DocumentLoader(chunk_size=256, chunk_overlap=30)
        assert loader.splitter.chunk_size == 256
        assert loader.splitter.chunk_overlap == 30

    def test_load_nonexistent_directory(self):
        loader = DocumentLoader()
        docs = loader.load_from_directory("/nonexistent/path")
        assert docs == []

    def test_build_parent_child_mapping_empty(self):
        loader = DocumentLoader()
        mapping = loader.build_parent_child_mapping([], [])
        assert mapping == {}


class TestDocRetrieverTool:
    """文档检索工具测试"""

    @patch("app.tools.doc_retriever._retriever")
    def test_tool_name(self, mock_retriever):
        assert doc_tool.name == "document_search"

    @patch("app.tools.doc_retriever._retriever")
    def test_tool_description(self, mock_retriever):
        assert len(doc_tool.description) > 20

    @patch("app.tools.doc_retriever._retriever")
    def test_tool_call_success(self, mock_retriever):
        mock_retriever.query.return_value = "相关文档片段内容"
        result = doc_tool.func("数据库死锁如何处理")
        assert result == "相关文档片段内容"
        mock_retriever.query.assert_called_once_with("数据库死锁如何处理")

    @patch("app.tools.doc_retriever._retriever")
    def test_tool_call_error(self, mock_retriever):
        mock_retriever.query.side_effect = Exception("检索服务不可用")
        result = doc_tool.func("查询")
        assert "文档检索失败" in result
