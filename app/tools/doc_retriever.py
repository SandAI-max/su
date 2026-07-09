from __future__ import annotations

from langchain_core.tools import Tool

from app.rag.retriever import DocumentRetriever


_retriever: DocumentRetriever | None = None


def _get_retriever() -> DocumentRetriever:
    global _retriever
    if _retriever is None:
        _retriever = DocumentRetriever(
            similarity_top_k=10,
            rerank_top_n=3,
        )
    return _retriever


def doc_search_tool_func(query: str) -> str:
    """搜索内部技术文档和 FAQ，返回相关文档片段"""
    try:
        result = _get_retriever().query(query)
        return result
    except Exception as e:
        return f"文档检索失败: {str(e)}"


doc_tool = Tool(
    name="document_search",
    func=doc_search_tool_func,
    description=(
        "适用于搜索内部技术文档、故障备忘录、FAQ、产品手册等非结构化文档。"
        "输入应为自然语言描述的问题或关键词（如'数据库死锁怎么处理'），"
        "工具会从知识库中检索最相关的文档片段并返回。"
    ),
)
