from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.tools.sql_tool import sql_tool


class TestSQLToolDefinition:
    """SQL 工具基础定义测试"""

    def test_tool_name(self):
        assert sql_tool.name == "sql_query"

    def test_tool_description_not_empty(self):
        assert len(sql_tool.description) > 20

    def test_tool_has_func(self):
        assert callable(sql_tool.func)


class TestSQLToolExecution:
    """SQL 工具执行逻辑测试（mock LLM）"""

    @patch("app.tools.sql_tool.nl_to_sql")
    def test_successful_query(self, mock_nl_to_sql):
        mock_nl_to_sql.return_value = {
            "status": "success",
            "sql": "SELECT COUNT(*) FROM users",
            "result": "[(100,)]",
        }
        result = sql_tool.func("查询用户总数")
        assert "SQL:" in result
        assert "结果:" in result
        mock_nl_to_sql.assert_called_once_with("查询用户总数")

    @patch("app.tools.sql_tool.nl_to_sql")
    def test_failed_query(self, mock_nl_to_sql):
        mock_nl_to_sql.return_value = {
            "status": "error",
            "message": "禁止执行 DROP 操作",
            "sql": "",
        }
        result = sql_tool.func("删除用户表")
        assert "查询失败" in result
        assert "DROP" in result

    @patch("app.tools.sql_tool.nl_to_sql")
    def test_empty_query(self, mock_nl_to_sql):
        mock_nl_to_sql.return_value = {
            "status": "success",
            "sql": "SELECT * FROM sales WHERE 1=0",
            "result": "[]",
        }
        result = sql_tool.func("查询不存在的数据")
        assert "结果: []" in result
