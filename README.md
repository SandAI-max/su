# 企业级智能决策助手 (Enterprise Agent)

基于大模型与多智能体协作技术，打通企业内部 SQL 数据库、PDF 文档、飞书消息、监控指标四类能力，实现自然语言驱动的复杂查询、推理与决策支持。

## 系统架构

```
用户 (Web / 飞书)
    │
    ▼
FastAPI 服务 ──→ 主控 Agent (LangGraph)
                    ├── SQL 查询 ──→ MySQL
                    ├── 文档检索 ──→ ChromaDB (BGE 嵌入 + 重排)
                    ├── 监控查询 ──→ psutil + system_metrics 表
                    ├── 飞书通知 ──→ 飞书开放 API
                    └── Redis 缓存 ──→ LLM (精确+语义) / RAG / Sessions / NL→SQL
```

### Agent 工作流程

```
用户 Query
  → IntentRouter 意图识别（embedding 60% + BM25 40%）
    → SystemMessage 提示优先调用的工具
      → LLM 决策（native function calling）
        → 需调用工具 → ToolNode 执行 → 结果反馈 LLM → 循环直到无工具调用
        → 无工具调用 → 输出最终回答
```

**注意**：使用的是 LangGraph 编译图（`langchain.agents.create_agent`），**不是** ReAct 文本推理。LLM 通过结构化 `tool_calls` 调用工具，不生成 "Thought/Action/Observation" 文本。

## 核心能力

- **自然语言 → SQL**：自动将业务问题转为 SQL，带自愈重试（`app/sql/executor.py`）
- **智能文档检索**：BGE 向量检索 + 重排器 rerank，精准命中答案
- **实时监控查询**：psutil 采集 CPU/内存/磁盘/网络，支持历史趋势分析与指定时间点回溯
- **飞书消息推送**：通过飞书机器人发送诊断报告、告警通知到群聊
- **Redis 缓存**：LLM 响应精确+语义缓存、RAG 缓存、会话列表缓存、NL→SQL 缓存，Redis 不可用时静默降级
- **流式响应**：SSE 协议，实时展示推理过程与工具调用轨迹
- **会话管理**：多会话置顶/重命名/删除，Agent 自动后台压缩历史摘要

## 快速开始

### 前置条件

- Python 3.10+
- Docker & Docker Compose
- DeepSeek API Key（填入 `DASHSCOPE_API_KEY` 环境变量——变量名虽为 DashScope，实际需要 DeepSeek key）

### 安装与启动

```bash
# 1. 克隆并安装
git clone <repo-url>
cd enterprise-agent
pip install -e ".[dev]"

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 DASHSCOPE_API_KEY（DeepSeek API key）和飞书凭据

# 3. 启动基础设施 (MySQL + ChromaDB + Redis)
# 注意：不要 docker compose up -d（会启动 api 容器抢占 8000 端口）
docker compose up -d redis chroma mysql

# 4. 文档入库（首次或文档更新后执行）
python scripts/init_db.py

# 5. 后台指标采集（新开终端，每分钟写入 system_metrics）
python scripts/collect_metrics.py

# 6. 启动开发服务器
python -m uvicorn app.main:app --reload --port 8000

# 7. 启动前端开发服务器（另一个终端）
cd frontend && npm run dev
```

Windows 一键启动（管理员 PowerShell）：`.\start.ps1`

### Docker 部署

```bash
# 启动全部服务（含 api 容器）
docker compose up -d

# 查看日志
docker compose logs -f api
```

### 使用示例

```bash
# 同步聊天
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Content-Type: application/json" \
  -d '{"query": "当前CPU使用率是多少", "session_id": "test-001"}'

# 流式聊天
curl -N -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"query": "数据库响应变慢了，帮我查一下原因", "session_id": "test-001"}'

# 查询会话列表
curl http://localhost:8000/api/v1/conversations/sessions

# 查询对话历史
curl "http://localhost:8000/api/v1/conversations?session_id=test-001"

# 清除会话
curl -X POST "http://localhost:8000/api/v1/session/clear?session_id=test-001"
```

## 项目结构

```
enterprise-agent/
├── app/                        # 核心后端
│   ├── main.py                # FastAPI 入口（lifespan 初始化日志+表）
│   ├── config.py              # pydantic-settings 配置（.env 加载）
│   ├── api/
│   │   ├── routes.py          # 8 个端点 + session 管理器
│   │   └── schemas.py         # Pydantic 请求/响应模型
│   ├── agent/
│   │   ├── master_agent.py   # MasterAgent（LangGraph，4 工具，缓存，存档压缩）
│   │   ├── callbacks.py       # TraceCallback（on_tool_start/end 追踪工具调用链）
│   │   ├── intent_router.py   # 意图识别（embedding 60% + BM25 40% 混合）
│   │   └── memory.py          # WindowMemory 对话窗口记忆
│   ├── tools/
│   │   ├── sql_tool.py        # sql_query：NL→SQL 并执行
│   │   ├── doc_retriever.py   # document_search：文档向量检索
│   │   └── external_tools.py # monitor_api + feishu_bot
│   ├── rag/
│   │   ├── embedding.py       # BGE 本地嵌入模型封装
│   │   ├── chroma_client.py   # ChromaDB PersistentClient 单例
│   │   ├── retriever.py       # 向量检索 + 重排 DocumentRetriever
│   │   └── loader.py          # PDF/Markdown 文档加载与切片
│   ├── sql/
│   │   ├── executor.py       # NL→SQL：生成→校验→执行（带 LLM 自愈重试）
│   │   ├── schema.py          # 4 张表的 schema 定义
│   │   └── few_shot.py        # Few-Shot 示例 + 动态选择器
│   └── utils/
│       ├── logger.py          # loguru 配置（控制台+JSON 文件）
│       ├── database.py        # SQLAlchemy 引擎 + 会话 CRUD 操作函数
│       └── cache.py           # Redis 封装（带 scan/raw_get/invalidate_region）
├── frontend/                  # Vue 3 + Vite 前端
│   └── vite.config.js         # dev 代理 /api → :8000
├── scripts/
│   ├── init_db.py             # 文档入库到 ChromaDB
│   ├── collect_metrics.py     # 后台指标采集（每分钟，保留 20 分钟）
│   └── init_mysql.py          # 初始化 MySQL 表结构
├── tests/
│   ├── test_api.py            # API 端点测试（含 SSE 流式）
│   ├── test_master_agent.py   # Agent 单元测试（记忆/回调/上下文构建）
│   ├── test_doc_retriever.py  # 文档检索测试（Chroma/加载器/工具）
│   └── test_sql_tool.py       # SQL 工具测试
├── data/
│   ├── chroma_db/             # ChromaDB 持久化（gitignore）
│   ├── documents/             # 源文档 PDF/MD
│   └── examples/              # Few-Shot SQL 样本
├── docker-compose.yml         # 4 服务编排（redis/api/chroma/mysql）
├── Dockerfile                 # 构建（含 torch CPU 源 + 预下载嵌入模型）
└── start.ps1                  # Windows 一键启动脚本
```

## 技术栈

| 组件 | 技术选型 |
|------|---------|
| 编程语言 | Python 3.10+ |
| Web 框架 | FastAPI + uvicorn |
| Agent 框架 | LangChain `create_agent`（LangGraph 编译图） |
| 文档处理 | LlamaIndex 加载 + 切片 |
| 向量数据库 | ChromaDB (PersistentClient) |
| 嵌入模型 | `BAAI/bge-small-zh-v1.5`（本地 HuggingFace） |
| 重排模型 | `BAAI/bge-reranker-large` |
| LLM | `deepseek-v4-flash` via DeepSeek API |
| 业务数据库 | MySQL 8.0 |
| 缓存 | Redis 7 (Alpine) |
| 前端 | Vue 3 + Vite (port 5173) |
| 容器化 | Docker & Docker Compose |

## 测试

```bash
# 全部测试（跳过慢速集成测试）
python -W ignore -m pytest tests/ -v --tb=short

# 单测
python -W ignore -m pytest tests/test_api.py::TestHealthEndpoint -v --tb=short

# 指定测试方法
python -W ignore -m pytest tests/test_master_agent.py::TestTraceCallback::test_on_tool_start -v --tb=short

# 集成测试（需 Redis/ChromaDB 运行）
python -W ignore -m pytest tests/ -m slow -v --tb=short
```

## 配置

所有配置通过 `.env` 文件加载（参考 `.env.example`），由 `app/config.py` 中 `Settings` 类管理：

| 变量 | 说明 |
|------|------|
| `DASHSCOPE_API_KEY` | DeepSeek API key（非 DashScope） |
| `DB_URL` | MySQL 连接串 |
| `REDIS_URL` | Redis 连接串 |
| `CHROMA_HOST` | ChromaDB 地址（仅 Docker 使用，本地用 PersistentClient） |
| `LOG_LEVEL` | 日志级别（DEBUG/INFO/WARNING/ERROR） |
| `MAX_TOOL_RETRIES` | SQL 执行自愈重试次数 |
| `FEISHU_APP_ID` / `FEISHU_APP_SECRET` / `FEISHU_CHAT_ID` | 飞书机器人凭据 |

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| GET | `/docs` | Swagger API 文档 |
| POST | `/api/v1/chat` | 同步聊天（自动分配 session_id） |
| POST | `/api/v1/chat/stream` | 流式聊天（SSE 事件流） |
| GET | `/api/v1/conversations/sessions` | 会话列表（置顶优先） |
| GET | `/api/v1/conversations` | 对话历史 |
| PATCH | `/api/v1/sessions/{id}/pin` | 切换置顶 |
| PATCH | `/api/v1/sessions/{id}/rename` | 重命名 |
| DELETE | `/api/v1/sessions/{id}` | 删除会话 |
| POST | `/api/v1/session/clear` | 清除会话记忆 |

## 环境变量说明

- `DASHSCOPE_API_KEY` 变量名沿用了旧称，实际保存的是 **DeepSeek API key**
- LLM 端点：`https://api.deepseek.com`（默认模型 `deepseek-v4-flash`）
- `CHROMA_HOST` 仅在 Docker 部署（ChromaDB 独立服务）时使用；本地开发用 `PersistentClient(path="./data/chroma_db")`
- `REDIS_URL` 中的密码默认为 `123456`，可在 `docker-compose.yml` 中通过 `REDIS_PASSWORD` 覆盖
- 飞书凭据（`FEISHU_*`）可留空，仅使用飞书通知功能时需要

## 许可证

MIT