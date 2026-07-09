# enterprise-agent

Python 3.10+ FastAPI + LangChain 多智能体系统。NL→SQL、文档 RAG、监控查询、飞书机器人、Vue 3 前端。

## Fast Start

```powershell
# ── 本地开发（热重载）：只启动基础设施，本地跑 uvicorn ──
# 注意：不要 docker compose up -d（会启动 api 容器抢占 8000 端口）
docker compose up -d redis chroma mysql

# 后台指标采集（新开终端）
python scripts/collect_metrics.py

# 文档入库（首次或文档更新后执行）
python scripts/init_db.py

# 开发服务器（热重载）
python -m uvicorn app.main:app --reload --port 8000

# 前端（另一个终端）
cd frontend && npm run dev
```

一键启动（管理员 PowerShell）：`.\start.ps1`

## LLM 真相

`DASHSCOPE_API_KEY` 实际存的是 **DeepSeek API key**（非阿里云 DashScope）。LLM 是 `deepseek-v4-flash` via `https://api.deepseek.com`。嵌入模型本地 `BAAI/bge-small-zh-v1.5`（HuggingFace）。

## 架构要点

- **入口** `app/main.py` — FastAPI lifespan 中执行 `setup_logger()` + `ensure_tables()`
- **`app/api/routes.py`** — 端点：`POST /chat`、`POST /chat/stream`（SSE）、`GET /conversations/sessions`、`GET /conversations`、`PATCH /sessions/{id}/pin`、`PATCH /sessions/{id}/rename`、`DELETE /sessions/{session_id}`、`POST /session/clear`
- **`app/agent/master_agent.py`** — `MasterAgent`，使用 `langchain.agents.create_agent`（LangGraph 编译图，**非 ReAct 文本推理**，而是 native function calling 循环）。4 个工具：`sql_query`、`document_search`、`monitor_api`、`feishu_bot`
- **`app/agent/callbacks.py`** — `TraceCallback` 使用 `on_tool_start/on_tool_end`（**不是** `on_agent_action`，LangGraph 不触发后者），通过 `run_id: UUID` 匹配并行工具调用
- 会话管理：内存 `_session_store: dict[str, MasterAgent]`。Agent 内部手动维护 `archive: list[dict]` + 异步后台摘要（`_summarize_background`），archive ≤5 轮保留完整，>5 轮时压缩为 `SystemMessage(摘要) + 最近4轮`
- Session 持久化：`save_conversation` 写入 MySQL `agent_logs` + `session_meta`（`INSERT IGNORE`）。Agent 初始化时 `_load_archive` 从 DB 恢复。

## 工具调用流程

```
用户 Query
  → IntentRouter 意图识别（embedding 60% + BM25 40%）
    → SystemMessage 提示优先调用的工具
      → LangGraph 模型节点（LLM 决定函数调用）
        → 有 tool_calls → ToolNode 执行
        → 无 tool_calls → 输出最终回答
```

## Redis 缓存

6 个缓存区域，Redis 不可用时静默降级：

| 区域 | key | TTL | 说明 |
|------|-----|-----|------|
| `rag` | `md5(query)` | 1800s | `DocumentRetriever.search()` |
| `llm` | `md5(query)` | 3600s | 精确匹配，仅纯文档/无工具调用时写入 |
| `llm_sem` | `llm_sem:{md5(query)}` | 3600s | 语义索引，存 embedding + 指向 `llm:` 的 exact_key |
| `monitor` | `{metric}:{range}` | 30-300s | `_query_historical_stats` |
| `sessions` | `list` | 10s | `query_sessions`，保存对话时失效 |
| `nl_sql` | `md5(nl_query)` | 300s | `nl_to_sql` 在 `sql/executor.py` 中 |

**语义缓存**：精确未命中时用 `bge-small-zh-v1.5` 算 embedding，余弦相似度 >0.85 视为命中（`_semantic_cache_lookup`）。语义索引通过 `cache.scan("llm_sem")` 全量扫描。

## 关键约定

- 所有 `__init__.py` 必须 `from __future__ import annotations`
- 日志只允许 `loguru`，禁止 `logging`
- SQL 执行器阻挡非 SELECT（DROP/ALTER/TRUNCATE/DELETE/UPDATE/INSERT/CREATE）
- MySQL 引擎必须 `pool_pre_ping=True`（`database.py` + `external_tools.py` 各有一个 engine，`collect_metrics.py` 也有一个）
- ChromaDB 本地 `PersistentClient(path="./data/chroma_db")`，`CHROMA_HOST` 仅用于 Docker 部署
- 前端 Vue 3 + Vite，dev server 5173，`/api` 和 `/health` 代理到 8000

## 测试

```bash
python -W ignore -m pytest tests/ -v --tb=short           # 全部
python -W ignore -m pytest tests/test_api.py::TestHealthEndpoint -v --tb=short  # 单测
python -W ignore -m pytest tests/ -m slow -v --tb=short    # 集成测试（依赖 Redis/ChromaDB）
python -W ignore -m pytest tests/test_master_agent.py::TestTraceCallback::test_on_tool_start -v --tb=short  # 指定测试方法
```

## 数据库

MySQL 8.0 Docker，`mysql+pymysql://root:pass@localhost:3306/enterprise`。`ensure_tables()` 在 `lifespan` 中调用，自动创建 `session_meta` 表。`agent_logs` 自动创建（首次 `save_conversation` 时）。`system_metrics` 表由 `scripts/collect_metrics.py` 自动创建。

## 工具参数格式

所有工具接收 `str` 输入，由 LangChain 自动从 LLM 的 `tool_calls` 提取：

- **sql_query**: 自然语言描述的数据查询需求
- **document_search**: 自然语言描述的问题或关键词
- **monitor_api**: 逗号分隔的 key=value 格式，如 `metric=cpu_usage, range=30m` 或 `metric=all, time_point=2026-07-08 13:45:35`
- **feishu_bot**: 逗号分隔的 `message=内容`

## 数据库

- `scripts/init_db.py` — 文档入库到 ChromaDB
- `scripts/collect_metrics.py` — 每分钟系统指标采集，仅保留 20 分钟数据
- `scripts/init_mysql.py` — 初始化 MySQL 表结构