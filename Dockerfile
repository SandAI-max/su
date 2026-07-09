FROM python:3.10-slim

WORKDIR /app

# 安装系统依赖（仅保留 curl 用于健康检查）
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 安装 Python 依赖
COPY pyproject.toml .
# 先装 CPU-only torch（官方 CPU 源，加大超时重试）
RUN pip install --no-cache-dir torch \
    --index-url https://download.pytorch.org/whl/cpu \
    --timeout 300 --retries 10

# 再装项目其余依赖（清华 PyPI 源）
RUN pip install --no-cache-dir -e . \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    --trusted-host pypi.tuna.tsinghua.edu.cn \
    --timeout 300 --retries 10

# 预下载嵌入模型（避免运行时下载导致 httpx client 关闭）
COPY app/rag/embedding.py app/rag/embedding.py
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5', trust_remote_code=True)"

# 复制代码
COPY . .

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
