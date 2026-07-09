"""调试：查看检索返回的字段结构"""
import json
from app.rag.retriever import DocumentRetriever, _get_reranker

# 先预加载 reranker（仅一次）
print("Pre-loading reranker...")
get_reranker = _get_reranker(top_n=3)
print("Reranker loaded")

r = DocumentRetriever(similarity_top_k=3, rerank_top_n=3)
res = r.search("迟到怎么处罚")

print(f"Number of results: {len(res)}")
for i, item in enumerate(res):
    meta = item.get("metadata", {})
    text = item.get("text", "")
    print(f"\nresult[{i}]:")
    print(f"  score:       {item.get('score')}")
    print(f"  doc_id:      {item.get('doc_id')}")
    print(f"  text[:120]:  {text[:120]}")
    print(f"  metadata keys: {list(meta.keys())}")
    print(f"  metadata:    {json.dumps(meta, ensure_ascii=False)[:300]}")