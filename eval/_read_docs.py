"""读取所有文档内容，为构建 ground-truth 做准备"""

import json
from pathlib import Path
from app.rag.loader import DocumentLoader
from app.rag.chroma_client import ChromaClient
from app.rag.embedding import EnterpriseEmbedding

loader = DocumentLoader(chunk_size=512, chunk_overlap=50)
docs_dir = str(Path(__file__).resolve().parent.parent / "data" / "documents")

documents = loader.load_from_directory(docs_dir)
print(f"Loaded {len(documents)} documents")

all_texts = {}
for d in documents:
    fname = d.metadata.get("file_name", "unknown")
    text = d.text
    all_texts[fname] = text
    print(f"\n{'='*60}")
    print(f"=== {fname} ({len(text)} chars) ===")
    print(f"{'='*60}")
    print(text[:3000])
    if len(text) > 3000:
        print(f"\n... (truncated, total {len(text)} chars)")

with open(Path(__file__).parent / "_doc_texts.json", "w", encoding="utf-8") as f:
    json.dump(all_texts, f, ensure_ascii=False, indent=2)
print("\n\nSaved to eval/_doc_texts.json")
