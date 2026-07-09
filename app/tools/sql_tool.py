from __future__ import annotations

from langchain_core.tools import Tool

from app.sql.executor import nl_to_sql


def sql_query_tool_func(nl_query: str) -> str:
    """将自然语言查询转为 SQL 并执行，返回查询结果"""
    result = nl_to_sql(nl_query)
    if result["status"] == "success":
        return f"SQL: {result['sql']}\n结果: {result['result']}"
    return f"查询失败: {result['message']}"


sql_tool = Tool(
    name="sql_query",
    func=sql_query_tool_func,
    description=(
        "适用于查询数据库中的业务数据，如销售报表、用户统计、部署记录等。"
        "输入应为自然语言描述的数据查询需求（如'上个月销售额最高的产品'），"
        "工具会自动转为 SQL 并返回执行结果。"
    ),
)
