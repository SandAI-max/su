from __future__ import annotations

SCHEMA_DESCRIPTION: dict[str, dict] = {
    "system_metrics": {
        "description": "系统性能监控指标表，每行记录一个时间点的系统状态",
        "columns": {
            "id": "主键，自增整数",
            "collect_time": "数据采集时间，datetime，用于时间范围筛选",
            "cpu_usage": "CPU使用率，百分比，decimal(5,2)，如 45.50",
            "memory_usage": "内存使用率，百分比，decimal(5,2)",
            "disk_usage": "磁盘使用率，百分比，decimal(5,2)",
            "disk_io": "磁盘IO速率，MB/s，decimal(10,2)",
            "network_traffic": "网络吞吐速率，MB/s，decimal(10,2)",
            "qps": "系统每秒请求数，整数",
            "error_rate": "错误率，百分比，decimal(5,2)，如 1.50 表示1.5%",
            "created_at": "记录创建时间，自动填充",
        },
        "example_queries": [
            "当前CPU使用率是多少",
            "过去24小时内存使用率趋势",
            "查询系统平均QPS",
        ],
    },
    "alarm_records": {
        "description": "告警记录表，每次系统告警一条记录",
        "columns": {
            "id": "主键，自增整数",
            "alarm_time": "告警发生时间，datetime",
            "alarm_type": "告警类型，varchar(50)，可选值：CPU, MEMORY, DISK, NETWORK, APP",
            "severity": "严重级别，varchar(20)，可选值：INFO, WARNING, CRITICAL",
            "content": "告警内容描述，varchar(500)",
            "source": "告警来源，varchar(100)，如'系统监控'、'APM监控'",
            "status": "处理状态，tinyint，1-未处理，2-处理中，3-已解决",
            "handler": "处理人姓名，varchar(100)，可为NULL",
            "handled_at": "处理完成时间，datetime，可为NULL",
            "created_at": "记录创建时间，自动填充",
        },
        "example_queries": [
            "最近有哪些未处理的告警",
            "本周CPU告警次数",
            "查询严重级别为CRITICAL的告警",
        ],
    },
    "app_deployments": {
        "description": "应用发布记录表，每次代码发布一条记录",
        "columns": {
            "id": "主键，自增整数",
            "app_name": "应用名称，varchar(100)，如 api-gateway, user-service",
            "version": "版本号，varchar(50)，如 v2.3.1",
            "deploy_time": "发布时间，datetime",
            "status": "发布状态，varchar(20)，可选值：pending, running, success, failed, rollback",
            "operator": "操作人姓名，varchar(100)",
            "commit_id": "Git提交哈希，varchar(40)，可为NULL",
            "description": "发布说明，text，可为NULL",
            "created_at": "记录创建时间，自动填充",
        },
        "example_queries": [
            "最近一次发布的版本是什么",
            "本月发布失败次数",
            "查询api-gateway的发布历史",
        ],
    },
    "agent_logs": {
        "description": "Agent对话日志表，记录每次用户与Agent的交互",
        "columns": {
            "id": "主键，自增整数",
            "session_id": "会话ID，varchar(100)，用于关联同一会话的多轮对话",
            "query": "用户提问内容，text",
            "answer": "Agent回答内容，text，可为NULL",
            "tools_used": "使用的工具列表，JSON格式，可为NULL",
            "execution_time": "执行耗时，毫秒，int，可为NULL",
            "token_usage": "Token消耗量，int，可为NULL",
            "created_at": "对话时间，自动填充",
        },
        "example_queries": [
            "查询最近10条对话记录",
            "统计今日Agent调用次数",
        ],
    },
}
