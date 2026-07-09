"""切片文档并保存 chunk 信息，供 ground-truth 标注使用"""

import json
from pathlib import Path

from app.rag.loader import DocumentLoader
from app.rag.embedding import EnterpriseEmbedding

loader = DocumentLoader(chunk_size=512, chunk_overlap=50)
docs_dir = str(Path(__file__).resolve().parent.parent / "data" / "documents")

documents = loader.load_from_directory(docs_dir)
nodes = loader.split_documents(documents)

chunks = []
for i, node in enumerate(nodes):
    meta = node.metadata.copy()
    meta["chunk_index"] = i
    chunks.append({
        "chunk_id": f"chunk_{i:04d}",
        "doc_name": meta.get("file_name", "unknown"),
        "text": node.get_content(),
        "metadata": meta,
    })

out_path = Path(__file__).parent / "_chunks.json"
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(chunks, f, ensure_ascii=False, indent=2)

print(f"Total chunks: {len(chunks)}")
for c in chunks:
    print(f"  {c['chunk_id']} | {c['doc_name']:40s} | {len(c['text']):4d} chars | {c['text'][:80]}...")
