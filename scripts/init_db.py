"""文档入库脚本：加载 documents/ 目录下的文档，切片后写入 ChromaDB"""

from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

from app.rag.chroma_client import ChromaClient
from chromadb.errors import ChromaError
from app.rag.embedding import EnterpriseEmbedding
from app.rag.loader import DocumentLoader
from app.utils.cache import cache


def main(doc_dir: str | None = None):
    if doc_dir is None:
        doc_dir = str(Path(__file__).resolve().parent.parent / "data" / "documents")

    doc_path = Path(doc_dir)
    if not doc_path.exists():
        logger.error("文档目录不存在: {}", doc_dir)
        sys.exit(1)

    # 删除旧集合（维度可能不匹配）
    client = ChromaClient.get_instance()
    try:
        client.delete_collection("tech_docs")
        logger.info("已删除旧集合 tech_docs")
    except Exception:
        logger.info("集合 tech_docs 不存在，跳过删除")

    # 初始化
    loader = DocumentLoader(chunk_size=512, chunk_overlap=50)
    embedding = EnterpriseEmbedding()
    collection = ChromaClient.get_or_create_collection("tech_docs")

    # 加载文档
    logger.info("正在加载文档: {}", doc_dir)
    documents = loader.load_from_directory(doc_dir)
    logger.info("已加载 {} 个文档", len(documents))

    # 切片
    logger.info("正在切片...")
    nodes = loader.split_documents(documents)
    logger.info("切片完成, 共 {} 个节点", len(nodes))

    # 生成嵌入并写入 ChromaDB
    logger.info("正在写入 ChromaDB...")
    texts = [node.get_content() for node in nodes]
    metadatas = []
    ids = []

    for i, node in enumerate(nodes):
        meta = node.metadata.copy()
        meta["doc_id"] = node.ref_doc_id or f"doc_{i}"
        meta["chunk_index"] = i
        metadatas.append(meta)
        ids.append(node.id_ or f"node_{i}")

    # 分批写入 (ChromaDB 单次写入建议不超过 100 条)
    batch_size = 100
    for i in range(0, len(texts), batch_size):
        batch_texts = texts[i : i + batch_size]
        batch_metadatas = metadatas[i : i + batch_size]
        batch_ids = ids[i : i + batch_size]

        # 生成批量嵌入
        batch_embeddings = embedding._get_text_embeddings(batch_texts)

        collection.add(
            embeddings=batch_embeddings,
            documents=batch_texts,
            metadatas=batch_metadatas,
            ids=batch_ids,
        )
        logger.info("已写入 {}/{} 条", min(i + batch_size, len(texts)), len(texts))

    # 文档更新后失效相关缓存
    cache.invalidate_region("rag")
    logger.info("RAG 缓存已失效")

    logger.info("入库完成! 共 {} 条向量记录", collection.count())


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="文档入库脚本")
    parser.add_argument(
        "--doc-dir",
        type=str,
        default=None,
        help="文档目录路径，默认为 data/documents",
    )
    args = parser.parse_args()
    main(args.doc_dir)
