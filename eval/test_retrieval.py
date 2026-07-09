"""RAG 检索评估：Hit Rate, MRR, Precision, Distinct Ratio, NDCG

用法：
    python -m pytest eval/test_retrieval.py -v
    python eval/test_retrieval.py              # 直接运行打印报告
"""

import json
import math
from pathlib import Path

from app.rag.retriever import DocumentRetriever


def _load_ground_truth() -> list[dict]:
    path = Path(__file__).parent / "ground_truth.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _recall_at_k(retrieved_ids: set[str], relevant_ids: set[str], k: int) -> float:
    """recall@k：检索到的相关文档数 / 总相关文档数"""
    if not relevant_ids:
        return 0.0
    return len(retrieved_ids & relevant_ids) / len(relevant_ids)


def _precision_at_k(retrieved_ids: set[str], relevant_ids: set[str], k: int) -> float:
    """precision@k：检索结果中相关文档占比"""
    if k == 0:
        return 0.0
    return len(retrieved_ids & relevant_ids) / k


def _mrr(retrieved: list[str], relevant_ids: set[str]) -> float:
    """Mean Reciprocal Rank：第一个相关结果的倒数排名"""
    for i, rid in enumerate(retrieved, 1):
        if rid in relevant_ids:
            return 1.0 / i
    return 0.0


def _ndcg_at_k(retrieved: list[str], relevant_ids: set[str], k: int) -> float:
    """NDCG@k：归一化折损累计增益"""
    dcg = 0.0
    for i, rid in enumerate(retrieved[:k], 1):
        if rid in relevant_ids:
            dcg += 1.0 / math.log2(i + 1)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(relevant_ids), k) + 1))
    return dcg / idcg if idcg > 0 else 0.0


def _distinct_ratio(retrieved: list[str], relevant_ids: set[str]) -> float:
    """Distinct Ratio：Top-K 中唯一相关片段占比（衡量多样性）"""
    if not retrieved:
        return 1.0
    relevant_in_retrieved = [r for r in retrieved if r in relevant_ids]
    unique = len(set(relevant_in_retrieved))
    total = len(relevant_in_retrieved) if relevant_in_retrieved else 1
    return unique / total


# 模块级单例，避免每次重新加载 reranker 模型和 ChromaDB index
_retriever_instance: DocumentRetriever | None = None


def _get_retriever() -> DocumentRetriever:
    global _retriever_instance
    if _retriever_instance is None:
        _retriever_instance = DocumentRetriever(similarity_top_k=10, rerank_top_n=3)
    return _retriever_instance


def _get_chunk_id(node: dict) -> str:
    """从检索结果中提取 chunk_id"""
    meta = node.get("metadata", {})
    idx = meta.get("chunk_index")
    if idx is not None:
        return f"chunk_{idx:04d}"
    return node.get("doc_id", "")


def evaluate_retrieval() -> dict:
    gt = _load_ground_truth()
    retriever = _get_retriever()

    # 按难度分组存储结果
    results_by_difficulty: dict[str, list[dict]] = {
        "simple": [], "medium": [], "multi_hop": [], "negative": []
    }

    all_results = []

    for item in gt:
        qid = item["id"]
        question = item["question"]
        relevant = set(item["relevant_chunks"])

        # 检索
        results = retriever.search(question)
        # 先取 top-10 （retriever 阶段）
        retrieved_all = results[:10]
        # 再取 top-3 （rerank 后）
        retrieved_reranked = results[:3]

        retrieved_ids_all = set()
        retrieved_ids_reranked = []
        for r in retrieved_all:
            cid = _get_chunk_id(r)
            retrieved_ids_all.add(cid)
        for r in retrieved_reranked:
            cid = _get_chunk_id(r)
            retrieved_ids_reranked.append(cid)

        # 计算指标
        entry = {
            "question": question,
            "difficulty": item["difficulty"],
            "hit_rate@10": 1.0 if retrieved_ids_all & relevant else 0.0,
            "recall@10": _recall_at_k(retrieved_ids_all, relevant, 10),
            "mrr@10": _mrr(retrieved_ids_reranked, relevant) if relevant else 0.0,
            "hit_rate@3": 1.0 if set(retrieved_ids_reranked[:3]) & relevant else 0.0,
            "precision@3": _precision_at_k(set(retrieved_ids_reranked[:3]), relevant, 3),
            "ndcg@3": _ndcg_at_k(retrieved_ids_reranked, relevant, 3),
            "distinct_ratio": _distinct_ratio(retrieved_ids_reranked, relevant),
            "retrieved_ids": retrieved_ids_reranked[:5],
            "relevant_ids": list(relevant),
        }

        all_results.append(entry)
        diff = item["difficulty"]
        if diff in results_by_difficulty:
            results_by_difficulty[diff].append(entry)

    # 汇总
    def _avg(lst: list[float]) -> float:
        return round(sum(lst) / len(lst), 4) if lst else 0.0

    summary = {
        "total_questions": len(all_results),
        "overall": {
            "hit_rate@10": _avg([r["hit_rate@10"] for r in all_results]),
            "recall@10": _avg([r["recall@10"] for r in all_results if r["relevant_ids"]]),
            "mrr@10": _avg([r["mrr@10"] for r in all_results]),
            "hit_rate@3": _avg([r["hit_rate@3"] for r in all_results]),
            "precision@3": _avg([r["precision@3"] for r in all_results]),
            "ndcg@3": _avg([r["ndcg@3"] for r in all_results]),
            "distinct_ratio": _avg([r["distinct_ratio"] for r in all_results]),
        },
        "by_difficulty": {},
        "details": all_results,
    }

    for diff, items in results_by_difficulty.items():
        if items:
            summary["by_difficulty"][diff] = {
                "count": len(items),
                "hit_rate@10": _avg([r["hit_rate@10"] for r in items]),
                "hit_rate@3": _avg([r["hit_rate@3"] for r in items]),
                "mrr@10": _avg([r["mrr@10"] for r in items]),
                "precision@3": _avg([r["precision@3"] for r in items]),
                "ndcg@3": _avg([r["ndcg@3"] for r in items]),
            }

    return summary


def print_report(summary: dict):
    print("=" * 60)
    print("RAG RETRIEVAL EVALUATION REPORT")
    print("=" * 60)
    o = summary["overall"]
    print(f"\nTotal questions: {summary['total_questions']}")
    print(f"\n--- Overall ---")
    print(f"  Hit Rate@10:         {o['hit_rate@10']:.2%}")
    print(f"  Recall@10:           {o['recall@10']:.2%}")
    print(f"  MRR@10:              {o['mrr@10']:.4f}")
    print(f"  Hit Rate@3:          {o['hit_rate@3']:.2%}")
    print(f"  Precision@3:         {o['precision@3']:.2%}")
    print(f"  NDCG@3:              {o['ndcg@3']:.4f}")
    print(f"  Distinct Ratio:      {o['distinct_ratio']:.2%}")

    print(f"\n--- By Difficulty ---")
    for diff, d in summary["by_difficulty"].items():
        print(f"  [{diff}] ({d['count']} qs)")
        print(f"    Hit Rate@10: {d['hit_rate@10']:.2%}  |  Hit Rate@3: {d['hit_rate@3']:.2%}  |  MRR: {d['mrr@10']:.4f}")
        print(f"    Precision@3: {d['precision@3']:.2%}  |  NDCG@3: {d['ndcg@3']:.4f}")

    # 保存报告
    out_path = Path(__file__).parent / "_retrieval_report.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\nReport saved to {out_path}")


if __name__ == "__main__":
    summary = evaluate_retrieval()
    print_report(summary)
