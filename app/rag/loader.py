from __future__ import annotations

from pathlib import Path
from typing import Any

from llama_index.core import Document
from llama_index.core.node_parser import SentenceSplitter


class DocumentLoader:
    """文档加载与切片"""

    def __init__(
        self,
        chunk_size: int = 512,
        chunk_overlap: int = 50,
    ):
        self.splitter = SentenceSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

    def _load_pdf(self, path: Path) -> str:
        """使用 pypdf 提取 PDF 文本"""
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        texts = []
        for page in reader.pages:
            t = page.extract_text()
            if t.strip():
                texts.append(t)
        return "\n".join(texts)

    def _load_markdown(self, path: Path) -> str:
        """读取 Markdown 文本"""
        return path.read_text(encoding="utf-8")

    def load_from_directory(self, directory: str | Path) -> list[Document]:
        """加载目录下所有 PDF 和 Markdown 文档"""
        docs = []
        for path in Path(directory).rglob("*"):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            try:
                if ext == ".pdf":
                    text = self._load_pdf(path)
                elif ext in (".md", ".txt"):
                    text = self._load_markdown(path)
                else:
                    continue
                if text.strip():
                    docs.append(Document(
                        text=text,
                        metadata={
                            "file_path": str(path),
                            "file_name": path.name,
                            "file_type": ext,
                        },
                    ))
            except Exception as e:
                import logging
                logging.warning("跳过文件 %s: %s", path, e)
        return docs

    def load_from_file(self, file_path: str | Path) -> list[Document]:
        """加载单个文档"""
        return self.load_from_directory(Path(file_path).parent)

    def split_documents(
        self, documents: list[Document], **kwargs: Any
    ) -> list[Document]:
        """将文档切分为节点"""
        nodes = self.splitter.get_nodes_from_documents(documents)
        return nodes

    def build_parent_child_mapping(
        self, documents: list[Document], nodes: list[Document]
    ) -> dict[str, str]:
        """构建父子文档映射：node_id -> parent_doc_id"""
        doc_text_map = {id(doc): doc.text for doc in documents}
        mapping = {}
        for node in nodes:
            parent_id = node.ref_doc_id
            if parent_id:
                mapping[node.id_] = parent_id
        return mapping
