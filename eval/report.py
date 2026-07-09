"""RAG 评估报告汇总 — 合并检索 + 生成评估结果"""

import json
from pathlib import Path


def load_json(name: str) -> dict:
    path = Path(__file__).parent / name
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"error": f"{name} not found"}


def main():
    retrieval = load_json("_retrieval_report.json")
    generation = load_json("_generation_report.json")

    print("=" * 60)
    print("RAG EVALUATION — FINAL REPORT")
    print("=" * 60)

    # ── 检索评估结果 ──
    if "error" not in retrieval:
        o = retrieval.get("overall", {})
        print(f"\n📊 检索评估 ({retrieval.get('total_questions', '?')} 题)")
        print(f"  Hit Rate@10:         {o.get('hit_rate@10', 'N/A'):.2%}")
        print(f"  Recall@10:           {o.get('recall@10', 'N/A'):.2%}")
        print(f"  MRR@10:              {o.get('mrr@10', 'N/A'):.4f}")
        print(f"  Hit Rate@3:          {o.get('hit_rate@3', 'N/A'):.2%}")
        print(f"  Precision@3:         {o.get('precision@3', 'N/A'):.2%}")
        print(f"  NDCG@3:              {o.get('ndcg@3', 'N/A'):.4f}")
        print(f"  Distinct Ratio:      {o.get('distinct_ratio', 'N/A'):.2%}")

        by_diff = retrieval.get("by_difficulty", {})
        if by_diff:
            print(f"\n  按难度拆分:")
            for diff, d in by_diff.items():
                print(f"    [{diff}] ({d['count']}题)  HR@10={d['hit_rate@10']:.0%}  HR@3={d['hit_rate@3']:.0%}  P@3={d['precision@3']:.0%}  NDCG@3={d['ndcg@3']:.2f}")
    else:
        print(f"\n  ⚠️ {retrieval['error']}")

    # ── 生成评估结果 ──
    if "error" not in generation:
        print(f"\n📝 生成评估 ({generation.get('total', '?')} 题)")
        print(f"  Faithfulness:        {generation.get('faithfulness', 'N/A'):.4f}")
        print(f"  Answer Relevancy:    {generation.get('answer_relevancy', 'N/A'):.4f}")
        note = generation.get("note")
        if note:
            print(f"  备注:                {note}")
    else:
        print(f"\n  ⚠️ {generation['error']}")

    # ── 综合评估 ──
    print(f"\n📋 综合结论")
    if "error" not in retrieval and "error" not in generation:
        f_val = generation.get("faithfulness", 0)
        hr_val = retrieval.get("overall", {}).get("hit_rate@3", 0)

        issues = []
        if hr_val < 0.85:
            issues.append("Hit Rate@3 < 85%，需要优化检索（chunk_size / embedding / top_k）")
        if f_val < 0.8 and f_val != 0:
            issues.append("Faithfulness < 0.8，生成质量不足，优先优化检索后再优化生成")
        pr_val = retrieval.get("overall", {}).get("precision@3", 0)
        if pr_val < 0.6:
            issues.append("Precision@3 < 60%，检索噪声过高，需减少 top_k 或优化 reranker")
        distinct = retrieval.get("overall", {}).get("distinct_ratio", 1)
        if distinct < 0.7:
            issues.append("Distinct Ratio < 70%，Top-K 结果重复度高，需要增加检索多样性")

        if not issues:
            print("  ✅ 整体评估通过，无严重问题")
        else:
            print("  ⚠️ 需要关注的问题:")
            for issue in issues:
                print(f"    - {issue}")
    else:
        print("  部分评估未完成，无法给出综合结论")

    print()


if __name__ == "__main__":
    main()
