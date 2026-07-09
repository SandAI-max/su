from __future__ import annotations

import re

from langchain_community.utilities.sql_database import SQLDatabase
from loguru import logger

from app.config import settings
from app.sql.few_shot import build_few_shot_prompt
from app.sql.schema import SCHEMA_DESCRIPTION
from app.utils.cache import CACHE_TTL, _md5, cache

BLOCKED_KEYWORDS = ["DROP", "ALTER", "TRUNCATE", "DELETE", "UPDATE", "INSERT", "CREATE"]

MAX_RETRIES = 2


def _build_schema_text() -> str:
    """将 schema 描述转为 LLM 友好的文本"""
    lines = []
    for table_name, meta in SCHEMA_DESCRIPTION.items():
        lines.append(f"### {table_name}: {meta['description']}")
        for col_name, col_desc in meta["columns"].items():
            lines.append(f"  - {col_name}: {col_desc}")
        if meta.get("example_queries"):
            lines.append(f"  示例查询: {', '.join(meta['example_queries'])}")
        lines.append("")
    return "\n".join(lines)


def _validate_sql(sql: str) -> str | None:
    """安全校验，返回错误信息或 None"""
    sql_upper = sql.upper().strip()
    if not sql_upper.startswith("SELECT"):
        return "错误：只允许执行 SELECT 查询"

    for kw in BLOCKED_KEYWORDS:
        if re.search(rf"\b{kw}\b", sql_upper) and kw != "SELECT":
            return f"错误：禁止执行 {kw} 操作，仅支持 SELECT 查询"

    return None


def _execute(sql: str) -> str:
    """执行 SQL 并返回结果"""
    db = SQLDatabase.from_uri(settings.db_url)
    return db.run(sql)


def _build_llm():
    """构建 LLM 实例 (Qwen via OpenAI-compatible API)"""
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model="deepseek-v4-flash",
        temperature=0.1,
        api_key=settings.dashscope_api_key,
        base_url="https://api.deepseek.com",
    )


def nl_to_sql(nl_query: str) -> dict:
    """自然语言 → SQL → 执行 → 结果

    返回:
        {"status": "success", "sql": "...", "result": "..."}
        或
        {"status": "error", "message": "..."}
    """
    # ── 缓存命中检查 ───────────────────────────────────────────
    cache_key = _md5(nl_query.strip().lower())
    cached = cache.get("nl_sql", cache_key)
    if cached is not None:
        logger.info("NL→SQL 缓存命中: query={}", nl_query[:50])
        return cached

    schema_text = _build_schema_text()
    prompt = build_few_shot_prompt(schema_text)
    llm = _build_llm()

    # 生成 SQL
    formatted_prompt = prompt.format(input=nl_query)
    response = llm.invoke(formatted_prompt)
    sql = response.content.strip()

    # 清理可能的 markdown 代码块
    sql = re.sub(r"^```sql\s*|```$", "", sql, flags=re.IGNORECASE).strip()

    # 安全校验
    error = _validate_sql(sql)
    if error:
        logger.warning("SQL 安全校验失败: {}", error)
        return {"status": "error", "message": error, "sql": sql}

    # 执行（带重试）
    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            result = _execute(sql)
            logger.info("SQL 执行成功 (attempt={}): {}", attempt + 1, sql)
            out = {"status": "success", "sql": sql, "result": result}
            cache.set("nl_sql", cache_key, out, ttl=CACHE_TTL)
            return out
        except Exception as e:
            last_error = str(e)
            logger.warning("SQL 执行失败 (attempt={}): {}", attempt + 1, last_error)
            if attempt < MAX_RETRIES:
                fix_prompt = (
                    f"上一条 SQL 执行出错：{last_error}\n"
                    f"请修正以下 SQL，只返回修正后的 SQL 语句：\n{sql}"
                )
                response = llm.invoke(fix_prompt)
                sql = response.content.strip()
                sql = re.sub(r"^```sql\s*|```$", "", sql, flags=re.IGNORECASE).strip()
                error = _validate_sql(sql)
                if error:
                    return {"status": "error", "message": error, "sql": sql}

    return {"status": "error", "message": f"执行失败: {last_error}", "sql": sql}
