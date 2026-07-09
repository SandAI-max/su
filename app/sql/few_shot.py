from __future__ import annotations

from langchain_core.example_selectors import SemanticSimilarityExampleSelector
from langchain_core.prompts import FewShotPromptTemplate, PromptTemplate
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings

from app.utils.cache import _md5

EXAMPLES = [
    {
        "question": "当前CPU使用率是多少",
        "query": "SELECT cpu_usage, collect_time FROM system_metrics ORDER BY collect_time DESC LIMIT 1",
    },
    {
        "question": "过去24小时内存使用率趋势",
        "query": "SELECT collect_time, memory_usage FROM system_metrics WHERE collect_time >= NOW() - INTERVAL 24 HOUR ORDER BY collect_time ASC",
    },
    {
        "question": "查询系统平均QPS",
        "query": "SELECT AVG(qps) AS avg_qps FROM system_metrics WHERE collect_time >= NOW() - INTERVAL 1 HOUR",
    },
    {
        "question": "最近有哪些未处理的告警",
        "query": "SELECT id, alarm_time, alarm_type, severity, content, source FROM alarm_records WHERE status = 1 ORDER BY alarm_time DESC",
    },
    {
        "question": "本周CPU告警次数",
        "query": "SELECT COUNT(*) AS count FROM alarm_records WHERE alarm_type = 'CPU' AND alarm_time >= DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY)",
    },
    {
        "question": "查询严重级别为CRITICAL的告警",
        "query": "SELECT id, alarm_time, alarm_type, content, source, status FROM alarm_records WHERE severity = 'CRITICAL' ORDER BY alarm_time DESC",
    },
    {
        "question": "最近一次发布的版本是什么",
        "query": "SELECT app_name, version, deploy_time, status, operator FROM app_deployments ORDER BY deploy_time DESC LIMIT 1",
    },
    {
        "question": "本月发布失败次数",
        "query": "SELECT COUNT(*) AS failed_count FROM app_deployments WHERE status = 'failed' AND deploy_time >= DATE_FORMAT(CURDATE(), '%Y-%m-01')",
    },
    {
        "question": "查询api-gateway的发布历史",
        "query": "SELECT version, deploy_time, status, operator, description FROM app_deployments WHERE app_name = 'api-gateway' ORDER BY deploy_time DESC",
    },
    {
        "question": "当前磁盘使用率",
        "query": "SELECT disk_usage, collect_time FROM system_metrics ORDER BY collect_time DESC LIMIT 1",
    },
    {
        "question": "告警处理情况统计",
        "query": "SELECT status, COUNT(*) AS count FROM alarm_records GROUP BY status",
    },
    {
        "question": "查询今日Agent调用次数",
        "query": "SELECT COUNT(*) AS call_count FROM agent_logs WHERE DATE(created_at) = CURDATE()",
    },
]

EXAMPLE_PROMPT = PromptTemplate(
    input_variables=["question", "query"],
    template="用户问题: {question}\nSQL查询: {query}",
)


# 模块级单例：避免每次重建 embedding 模型 + FAISS 索引
_example_selector: SemanticSimilarityExampleSelector | None = None


def _get_selector() -> SemanticSimilarityExampleSelector:
    global _example_selector
    if _example_selector is None:
        embeddings = HuggingFaceEmbeddings(
            model_name="BAAI/bge-small-zh-v1.5",
        )
        _example_selector = SemanticSimilarityExampleSelector.from_examples(
            examples=EXAMPLES,
            embeddings=embeddings,
            vectorstore_cls=FAISS,
            k=2,
            input_keys=["question"],
        )
    return _example_selector


def build_few_shot_prompt(schema_text: str) -> FewShotPromptTemplate:
    """构建带动态示例选择的 Few-Shot Prompt（selector 为模块级单例）"""
    return FewShotPromptTemplate(
        example_selector=_get_selector(),
        example_prompt=EXAMPLE_PROMPT,
        prefix=(
            "你是一个 MySQL 专家。请根据数据库表结构将用户问题转换为 SQL 查询。\n"
            "只返回 SQL 语句，不要额外解释。\n\n"
            f"数据库表结构说明:\n{schema_text}\n\n"
        ),
        suffix="用户问题: {input}\nSQL查询:",
        input_variables=["input"],
    )
