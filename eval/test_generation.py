"""RAG 生成质量评估：Faithfulness + Answer Relevancy

流程：
  1. 对 ground-truth 中每个问题，通过 Agent 实际运行获取 answer + contexts
  2. 使用 RAGAS + deepseek-v4-flash (temperature=0) 打分

用法：
    python eval/test_generation.py
"""

import json
import os
from pathlib import Path

from loguru import logger


def _load_ground_truth() -> list[dict]:
    path = Path(__file__).parent / "ground_truth.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _run_agent_predictions(eval_items: list[dict]) -> list[dict]:
    """通过 MasterAgent 实际生成回答，并获取检索到的文档上下文"""
    from app.agent.master_agent import MasterAgent
    from app.utils.cache import cache

    # 清除所有相关缓存，确保获取真实的 trace 上下文
    for region in ("llm", "llm_sem", "sessions"):
        cache.invalidate_region(region)
    logger.info("已清除 llm/llm_sem/sessions 缓存")

    agent = MasterAgent(session_id="eval_run", verbose=False)

    results = []
    for i, item in enumerate(eval_items):
        logger.info("[{}/{}] 运行: {}", i + 1, len(eval_items), item["question"][:60])
        try:
            resp = agent.run(item["question"], session_id="eval_session")
            answer = resp.get("answer", "")
            trace = resp.get("trace", [])
            # debug: 打印所有 trace 步骤
            logger.debug("[{}] trace steps: {}", i, [s.get("tool","?") for s in trace])
            # 从 trace 中提取检索到的上下文（如果有 document_search 调用）
            contexts = []
            for step in trace:
                if step.get("tool") == "document_search":
                    obs = step.get("observation", "")
                    if obs:
                        contexts.append(obs[:2000])
            logger.debug("[{}] contexts count={}, context_str_len={}", i, len(contexts), len("".join(contexts)))
        except Exception as e:
            logger.error("Agent 执行失败: {}", e)
            answer = ""
            contexts = []
            resp = {"trace": []}

        results.append({
            "question": item["question"],
            "answer": answer[:3000] if answer else "",
            "contexts": contexts if contexts else [""],
            "ground_truth": item["answer"],
            "difficulty": item["difficulty"],
        })

    return results


def _run_ragas_eval(predictions: list[dict]) -> dict:
    """直接使用 LLM 计算 Faithfulness（不依赖 RAGAS，绕开兼容性问题）"""
    from langchain_openai import ChatOpenAI
    from langchain_core.messages import HumanMessage, SystemMessage

    api_key = os.getenv("DASHSCOPE_API_KEY")
    os.environ["OPENAI_API_KEY"] = api_key or ""
    llm = ChatOpenAI(
        model="deepseek-v4-flash",
        temperature=0,
        api_key=api_key,
        base_url="https://api.deepseek.com",
    )

    total_scores = []
    for i, p in enumerate(predictions):
        answer = p.get("answer", "")
        contexts = p.get("contexts", [""])
        context_str = "\n\n".join(contexts) if contexts else ""

        logger.debug("[{}] answer_len={}, contexts={}, context_str_len={}",
                     i, len(answer), len(contexts), len(context_str))

        if not answer or not context_str:
            total_scores.append(0.0)
            continue

        # Step 1: 将答案拆解为原子陈述
        system_prompt = SystemMessage(
            content="你是一个评估助手。将给定的答案拆解为独立的、不可再分的原子陈述句。"
            "每个陈述必须是对一个具体事实的声明。返回 JSON 格式：{\"statements\": [...]}"
        )
        user_prompt = HumanMessage(content=f"答案：\n{answer}")
        resp = llm.invoke([system_prompt, user_prompt])
        try:
            import json, re
            text = resp.content.strip()
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
            statements = json.loads(text).get("statements", [])
        except Exception:
            statements = [s.strip() for s in answer.replace("。", "。\n").split("\n") if s.strip()]

        if not statements:
            total_scores.append(0.0)
            continue

        # Step 2: 逐句判断是否被上下文支持
        supported = 0
        for stmt in statements:
            check_prompt = [
                SystemMessage(content="你是一个评估助手。判断以下陈述是否能从给定的上下文中得到支持。"
                              "只回答 YES 或 NO，不要其他内容。"),
                HumanMessage(content=f"上下文：\n{context_str}\n\n陈述：{stmt}"),
            ]
            verdict = llm.invoke(check_prompt).content.strip().upper()
            if verdict.startswith("YES"):
                supported += 1

        total_scores.append(supported / len(statements))

    faithfulness = sum(total_scores) / len(total_scores) if total_scores else 0.0
    return {
        "faithfulness": round(faithfulness, 4),
        "answer_relevancy": 0.0,
        "total": len(predictions),
        "note": "LLM 直接评估（DeepSeek judge），非 RAGAS 标准指标，仅供参考",
    }


def _run_fallback_eval(predictions: list[dict]) -> dict:
    """RAGAS 不可用时的降级评估：用一个简单的字符串相似度做参考"""
    total = len(predictions)
    logger.info("Fallback evaluation for {} samples...", total)

    faithful_scores = []
    for p in predictions:
        gt = p["ground_truth"].lower()
        ans = p["answer"].lower()
        # 简单关键词匹配作为参考
        gt_keywords = set(gt) - set(" ，。！？、：；")
        ans_keywords = set(ans) - set(" ，。！？、：；")
        overlap = len(gt_keywords & ans_keywords) / max(len(gt_keywords), 1)
        faithful_scores.append(overlap)

    overall = sum(faithful_scores) / len(faithful_scores) if faithful_scores else 0.0

    return {
        "faithfulness": round(overall, 4),
        "answer_relevancy": 0.0,
        "total": total,
        "note": "fallback（关键词重叠近似），非 RAGAS 标准指标，仅供参考",
    }


def print_generation_report(result: dict, predictions: list[dict]):
    print("=" * 60)
    print("RAG GENERATION EVALUATION REPORT")
    print("=" * 60)

    if "error" in result:
        print(f"\n评估失败: {result['error']}")
        return

    print(f"\nFaithfulness:       {result.get('faithfulness', 'N/A')}")
    print(f"Answer Relevancy:   {result.get('answer_relevancy', 'N/A')}")
    print(f"Total items:        {result.get('total', len(predictions))}")
    note = result.get("note")
    if note:
        print(f"Note:               {note}")

    # 保存结果
    out_path = Path(__file__).parent / "_generation_report.json"
    report = {
        **result,
        "total": len(predictions),
        "predictions": [
            {
                "question": p["question"][:80],
                "difficulty": p["difficulty"],
                "answer_len": len(p["answer"]),
                "has_context": any(c.strip() for c in p["contexts"]),
            }
            for p in predictions
        ],
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\nReport saved to {out_path}")

    # 失败项明细
    failed = [p for p in predictions if not p["answer"]]
    if failed:
        print(f"\n⚠️ {len(failed)} questions returned empty answer:")
        for f_item in failed:
            print(f"  - {f_item['question'][:80]}")


def main():
    logger.info("开始 RAG 生成质量评估...")
    gt = _load_ground_truth()
    eval_items = [item for item in gt if item["difficulty"] != "negative"]
    # 调试用：限制样本数，设 None 跑全部
    MAX_SAMPLES = None
    if MAX_SAMPLES is not None:
        eval_items = eval_items[:MAX_SAMPLES]
        logger.info("调试模式: 仅运行 {} 个样本", MAX_SAMPLES)

    # Step 1: 运行 Agent 获取回答
    predictions = _run_agent_predictions(eval_items)

    # Step 2: 评估
    try:
        result = _run_ragas_eval(predictions)
        if "error" in result:
            result = _run_fallback_eval(predictions)
    except Exception as e:
        import traceback
        logger.error("RAGAS 评估失败，使用 fallback: {}", e)
        logger.error("Traceback:\n{}", traceback.format_exc())
        result = _run_fallback_eval(predictions)

    result["total"] = len(predictions)
    print_generation_report(result, predictions)


if __name__ == "__main__":
    main()