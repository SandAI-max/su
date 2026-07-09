# 企业级智能决策助手 — 架构设计文档

## 1. 总体架构

### 1.1 架构分层图

```
┌─────────────────────────────────────────────────────────────────────┐
│                        用户交互层                                    │
│          Web 管理端 (Vue/React)  ·  飞书机器人 ·  API 客户端         │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ HTTPS / SSE (流式)
┌───────────────────────────▼─────────────────────────────────────────┐
│                         API 服务层 (FastAPI)                         │
│  · 请求路由 & 会话管理                                               │
│  · 流式响应 (SSE)                                                    │
│  · 认证 & 鉴权                                                      │
│  · 请求/响应 数据校验 (Pydantic)                                    │
└───────────────────────────┬─────────────────────────────────────────┘
                            │
┌───────────────────────────▼─────────────────────────────────────────┐
│                      主控 Agent 层 (ReAct 范式)                      │
│                                                                     │
│  ┌─────────────────────────────────────────────────────────────┐    │
│  │                  主控 Agent (Master Agent)                   │    │
│  │  · 意图识别 & 任务拆解 (LLM ReAct 循环)                      │    │
│  │  · 工具选择 & 动态组合                                        │    │
│  │  · 上下文记忆 (ConversationBufferWindowMemory)               │    │
│  │  · 异常自愈 & 备用路径调度                                   │    │
│  │  · 推理轨迹记录 (Callback)                                   │    │
│  └─────────────────────────────────────────────────────────────┘    │
│                                                                     │
│  子 Agent (封装为 LangChain Tool 协议)                             │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────────┐           │
│  │ SQL 执行     │ │ 文档检索     │ │ 外部工具调用     │           │
│  │ 子 Agent     │ │ 子 Agent     │ │ 子 Agent         │           │
│  └──────┬───────┘ └──────┬───────┘ └───────┬──────────┘           │
│         │                │                 │                       │
└─────────┼────────────────┼─────────────────┼───────────────────────┘
          │                │                 │
┌─────────▼────────────────▼─────────────────▼───────────────────────┐
│                      数据服务层                                     │
│                                                                     │
│  ┌────────────────┐  ┌────────────────┐  ┌──────────────────────┐  │
│  │  PostgreSQL    │  │  ChromaDB      │  │  外部 API           │  │
│  │  · 业务数据库  │  │  · 文档向量库  │  │  · Prometheus 监控  │  │
│  │  · 工单系统    │  │  · 语义索引    │  │  · 飞书机器人 API   │  │
│  │  · CRM/ERP     │  │  · 元数据存储  │  │  · JIRA API        │  │
│  └────────────────┘  └────────────────┘  └──────────────────────┘  │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 1.2 核心设计模式

**多智能体协作 — 基于 LangChain Tool 协议**

每个子 Agent 被封装为一个 `Tool` 对象：

```
Tool(name="sql_query",
     description="执行 PostgreSQL 查询，输入为自然语言描述的查询需求",
     func=sql_agent_execute)
```

主 Agent 通过 Qwen 模型的 Function Calling 能力，根据用户问题动态选择、调用和组合这些 Tool。无需硬编码流程。

**ReAct 范式**：

主 Agent 对每个用户问题，循环执行以下步骤：

```
Thought:  分析当前状态，决定下一步需要做什么
Action:   调用某个 Tool（携带参数）
Observation: 获取 Tool 返回结果
  └──→ 循环，直到可以生成最终答案
```

示例：

```
Thought: 用户想知道数据库为什么变慢，我需要先查监控指标
Action: 调用 monitor_api_tool(metric="error_rate", range="30m")
Observation: 近 30 分钟错误率 15%，CPU 使用率 85%
Thought: 错误率偏高，需要关联最近的部署记录
Action: 调用 sql_query_tool("查询最近 1 小时的部署记录")
Observation: 30 分钟前有 v2.3.1 版本发布
Thought: 还需要看看历史故障文档有没有类似案例
Action: 调用 doc_search_tool("数据库变慢 锁升级")
...
Thought: 综合以上信息，可以给出诊断结论了
Final Answer: ...
```

## 2. Agent 详细设计

### 2.1 主控 Agent (Master Agent)

| 属性 | 说明 |
|------|------|
| **角色** | 任务理解、拆解、协调、最终回复生成 |
| **模式** | `AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION` |
| **LLM** | Qwen-Max (DashScope API)，temperature=0 |
| **记忆** | `ConversationBufferWindowMemory(k=5)` |
| **回调** | 自定义 `TraceCallback`，记录完整推理轨迹 |

**系统提示词核心逻辑**：

```
你是一个企业智能决策助手。
你可以使用以下工具：
1. sql_query: 查询数据库，适用于报表、数据统计、记录查询
2. document_search: 搜索内部技术文档和 FAQ，适用于知识查询
3. external_api: 调用外部 API（监控、飞书消息等）

规则：
- 如果需要同时查询多个数据源，先想清楚依赖关系，依次调用
- 工具返回错误时，尝试备用方案或降级处理
- 最终答案必须引用信息来源（SQL 结果 / 文档片段 / API 响应）
- 如果用户问题不明确，主动追问细节
```

### 2.2 SQL 执行子 Agent

| 属性 | 说明 |
|------|------|
| **角色** | 自然语言 → SQL → 执行 → 结果解读 |
| **LLM** | Qwen-Plus (DashScope API)，temperature=0.1 |
| **技术** | Few-Shot Prompting + 表结构语义映射 + 自纠错循环 |
| **安全** | 正则拦截 DROP/ALTER/TRUNCATE |

**处理流程**：

```
NL 查询输入
  │
  ▼
Schema 描述注入（表名、字段含义、关系）
  │
  ▼
Few-Shot 示例选择（语义相似度匹配 Top-2）
  │
  ▼
LLM 生成 SQL
  │
  ▼
安全校验（拦截危险操作）
  │
  ▼
执行 SQL → 成功 → 返回数据
  │
  └──→ 失败 → 错误信息回传 LLM → 修正 SQL（最多 2 次重试）
```

### 2.3 文档检索子 Agent

| 属性 | 说明 |
|------|------|
| **角色** | 文档加载 → 切片 → 嵌入 → 向量检索 → 重排 |
| **LLM** | Qwen-Turbo（用于 HyDE 假回答生成） |
| **嵌入** | DashScope text-embedding-v2 |
| **向量库** | ChromaDB（持久化到磁盘） |
| **重排** | bge-reranker-large（本地 ONNX 推理） |

**处理流程**：

```
用户查询
  │
  ▼
HyDE 查询改写：调用 LLM 生成"假设性回答"
  │  (e.g., "数据库死锁咋办" → 生成一段假回答)
  ▼
假回答向量化 (text-embedding-v2)
  │
  ▼
ChromaDB 向量检索 (Top-10)
  │
  ▼
父文档回溯：从小片段映射到完整章节
  │
  ▼
重排序 (bge-reranker-large) → Top-3
  │
  ▼
返回摘要 + 来源引用
```

### 2.4 外部工具调用子 Agent

| 属性 | 说明 |
|------|------|
| **角色** | 封装第三方 API 调用 |
| **工具清单** | Prometheus 监控查询、飞书消息推送、JIRA 工单操作 |

**标准化返回格式**：

```python
{
    "status": "success",  # 或 "error"
    "data": { ... },      # 返回数据
    "message": ""         # 错误信息（如有）
}
```

**异常自愈机制**：

- 主 Agent 检查 Tool 返回中的 `status` 字段
- 若为 `error`，主 Agent 在下一轮 Thought 中识别失败并选择备用路径
- 例如："监控 API 超时 → 检查本地缓存的最新指标 → 提示使用缓存数据"

## 3. 文档检索模块 (RAG) 详细设计

### 3.1 文档预处理

```python
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core import SimpleDirectoryReader

# 加载 PDF
documents = SimpleDirectoryReader("data/documents").load_data()

# 切片策略
splitter = SentenceSplitter(
    chunk_size=512,
    chunk_overlap=50,
)
nodes = splitter.get_nodes_from_documents(documents)
```

**切片策略对比**：

| 策略 | chunk_size | overlap | 适用场景 |
|------|-----------|---------|---------|
| SentenceSplitter | 512 | 50 | 通用技术文档 |
| SemanticSplitterNodeParser | 按段落 | 0 | 有清晰章节结构的文档 |

**父子文档关系**：

```
Parent Document (完整章节)
  ├── Child Node 1 (sentences 1-3)
  ├── Child Node 2 (sentences 4-7)
  └── Child Node 3 (sentences 8-10)
```

检索时先用 Child Node 匹配，再回溯到 Parent Document，保证上下文完整。

### 3.2 嵌入与存储

```python
import chromadb
from llama_index.vector_stores.chroma import ChromaVectorStore
from llama_index.core import StorageContext, VectorStoreIndex

chroma_client = chromadb.PersistentClient(path="./data/chroma_db")
chroma_collection = chroma_client.get_or_create_collection(
    name="tech_docs",
    metadata={"hnsw:space": "cosine"}
)
vector_store = ChromaVectorStore(chroma_collection=chroma_collection)
storage_context = StorageContext.from_defaults(vector_store=vector_store)
index = VectorStoreIndex.from_documents(
    documents,
    storage_context=storage_context,
    embed_model="text-embedding-v2"
)
```

### 3.3 检索增强实现

**HyDE (Hypothetical Document Embeddings)**：

```python
from llama_index.core.indices.query.query_transform import HyDEQueryTransform

hyde = HyDEQueryTransform(
    llm=llm,  # Qwen-Turbo
    include_original=True
)
query_bundle = hyde(user_query)
# query_bundle 同时包含原始查询 + 假回答，合并后检索
```

**重排序**：

```python
from llama_index.core.postprocessor import SentenceTransformerRerank

reranker = SentenceTransformerRerank(
    model="BAAI/bge-reranker-large",
    top_n=3
)
```

## 4. SQL 模块详细设计

### 4.1 表结构语义映射

```python
SCHEMA_DESCRIPTION = {
    "sales": {
        "description": "销售订单表，每笔订单一条记录",
        "columns": {
            "id": "主键",
            "product_name": "产品名称，varchar",
            "amount": "成交金额，单位元，decimal(12,2)",
            "date": "下单日期，date",
            "region": "区域，varchar",
            "sales_person": "销售员，varchar"
        }
    },
    "deployments": {
        "description": "应用发布记录表",
        "columns": {
            "id": "主键",
            "version": "版本号，如 v2.3.1",
            "deploy_time": "发布时间，timestamp",
            "status": "状态：success/failed/rolling_back",
            "operator": "操作人"
        }
    }
}
```

### 4.2 Few-Shot 示例库

```python
examples = [
    {
        "question": "最近一周新增用户数",
        "sql": "SELECT COUNT(*) FROM users WHERE created_at > now() - interval '7 days'"
    },
    {
        "question": "上个月销售额最高的三个产品",
        "sql": "SELECT product_name, SUM(amount) as total FROM sales "
               "WHERE date >= date_trunc('month', now() - interval '1 month') "
               "AND date < date_trunc('month', now()) "
               "GROUP BY product_name ORDER BY total DESC LIMIT 3"
    },
    {
        "question": "最近一次发布的版本是什么",
        "sql": "SELECT version, deploy_time FROM deployments "
               "ORDER BY deploy_time DESC LIMIT 1"
    }
]
```

### 4.3 安全执行

```python
import re
from langchain.sql_database import SQLDatabase

BLOCKED_KEYWORDS = ["DROP", "ALTER", "TRUNCATE", "DELETE", "UPDATE", "INSERT"]

def safe_execute(sql: str) -> str:
    # 安全校验
    for kw in BLOCKED_KEYWORDS:
        if re.search(rf'\b{kw}\b', sql, re.IGNORECASE):
            return "错误：禁止执行写操作，仅支持 SELECT 查询"

    db = SQLDatabase.from_uri("postgresql://...")
    try:
        result = db.run(sql)
        return result
    except Exception as e:
        return f"执行错误：{str(e)}"
```

## 5. API 接口设计

### 5.1 聊天接口

```
POST /api/v1/chat/stream
```

**请求体**：
```json
{
    "query": "数据库响应变慢了，帮我查一下原因",
    "session_id": "session_xxxxx",
    "stream": true
}
```

**响应（SSE 流式）**：
```
event: token
data: 我正在分析您的问题

event: token
data: 正在查询监控指标...

event: tool_call
data: {"tool": "monitor_api", "args": {"metric": "error_rate", "range": "30m"}}

event: tool_result
data: {"tool": "monitor_api", "result": {"error_rate": 15.2}}

event: token
data: 诊断结论：近 30 分钟错误率 15.2%

event: done
data: {"answer": "完整回复内容", "trace": [...]}
```

### 5.2 会话管理接口

```
POST /api/v1/session/create    → 创建新会话
GET  /api/v1/session/{id}      → 获取会话历史
POST /api/v1/session/clear     → 清空上下文
```

## 6. 部署架构

### 6.1 Docker Compose 编排

```yaml
version: '3.8'
services:
  api:
    build:
      context: .
      dockerfile: Dockerfile
    ports:
      - "8000:8000"
    environment:
      - DASHSCOPE_API_KEY=${DASHSCOPE_API_KEY}
      - DB_URL=postgresql://user:pass@postgres:5432/enterprise
    depends_on:
      postgres:
        condition: service_healthy
      chroma:
        condition: service_healthy
    volumes:
      - ./logs:/app/logs
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
    restart: unless-stopped

  chroma:
    image: chromadb/chroma:0.5.0
    ports:
      - "8001:8000"
    volumes:
      - ./data/chroma_db:/chroma/chroma
    environment:
      - IS_PERSISTENT=TRUE
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/v1/heartbeat"]
    restart: unless-stopped

  postgres:
    image: postgres:16-alpine
    environment:
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=pass
      - POSTGRES_DB=enterprise
    ports:
      - "5432:5432"
    volumes:
      - ./data/postgres:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U user -d enterprise"]
    restart: unless-stopped
```

### 6.2 环境变量

```bash
# .env 文件
DASHSCOPE_API_KEY=sk-xxxxx
DB_URL=postgresql://user:pass@postgres:5432/enterprise
CHROMA_URL=http://chroma:8000
LOG_LEVEL=INFO
MAX_TOOL_RETRIES=2
```

## 7. 关键技术挑战与应对

| 挑战 | 解决方案 | 实现方式 |
|------|---------|---------|
| 文档切分导致上下文断裂 | 父文档重排 + 句子窗口检索 | `SentenceWindowNodeParser` + `retriever_callback` |
| 复杂 SQL 生成错误 | 动态 Few-Shot + 自纠错 | `SemanticSimilarityExampleSelector` + 重试循环 |
| 多工具调用顺序混乱 | ReAct 的 Thought 步骤显式规划 | 主 Agent 系统提示词约束 |
| 流式输出中途断连 | SSE 心跳 + 前端重连 | FastAPI `StreamingResponse` + EventSource |
| 模型幻觉 | 强制引用来源 | 系统提示 + 后处理校验 |
| 服务响应时间长 | 并行工具调用 + 缓存 | `asyncio.gather` + Redis 缓存热点查询 |
| 飞书消息速率限制 | 队列削峰 + 指数退避重试 | `asyncio.Queue` + `tenacity` |

## 8. 开发路线图

```
第 1 周  ─ 基础设施搭建
  ├── Python 项目初始化 (pyproject.toml)
  ├── FastAPI 骨架 + 健康检查
  ├── Docker Compose 环境
  └── 配置管理

第 2-3 周 ─ 数据层构建
  ├── 文档加载 & 切片脚本
  ├── ChromaDB 向量库填充
  ├── 表结构语义描述
  └── Few-Shot 示例库

第 4-6 周 ─ Agent 开发
  ├── SQL 子 Agent (NL → SQL → 自纠错)
  ├── 文档检索子 Agent (HyDE + 重排)
  ├── 外部工具子 Agent (监控 + 飞书)
  ├── 主 Agent ReAct 循环
  └── 记忆 & Callback

第 7-8 周 ─ 业务集成
  ├── 流式 API 端点
  ├── 飞书机器人对接
  ├── 异常自愈调试
  └── 端到端测试

第 9 周  ─ 审计 & 优化
  ├── SQL 准确率回归测试
  ├── 检索命中率评估
  ├── 响应性能调优
  └── 日志 & 监控

第 10 周 ─ 部署 & 推广
  ├── Docker 镜像构建
  ├── CI/CD 流水线 (GitHub Actions)
  ├── 用户手册
  └── 培训推广
```
