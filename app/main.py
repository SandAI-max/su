from __future__ import annotations

import warnings

# 忽略 Python 3.14 下 langchain_core 的 pydantic v1 兼容性警告
warnings.filterwarnings("ignore", category=UserWarning, module="langchain_core")

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router as api_router
from app.config import settings
from app.utils.database import ensure_tables
from app.utils.logger import setup_logger

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logger()
    ensure_tables()
    yield


app = FastAPI(
    title="Enterprise Agent API",
    description="企业级智能决策助手 - 基于大模型与多智能体协作技术",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

# 生产环境：挂载前端构建产物
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIST)), name="static")


@app.get("/")
async def root():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return HTMLResponse(index.read_text(encoding="utf-8"))
    return HTMLResponse("""
    <html>
    <head><meta charset="utf-8"><title>Enterprise Agent</title></head>
    <body style="display:flex;justify-content:center;align-items:center;height:100vh;margin:0;font-family:sans-serif;background:#f5f5f5">
        <div style="text-align:center">
            <h1 style="color:#1677ff">欢迎使用钉钉智能决策多Agent</h1>
            <p style="color:#666">企业级智能决策助手 · FastAPI + LangChain + 多智能体协作</p>
            <p><a href="/docs" style="color:#1677ff">API 文档</a> · <a href="/health" style="color:#1677ff">健康检查</a></p>
            <p style="color:#999;margin-top:8px;font-size:13px">前端构建后自动启用 Vue 界面</p>
        </div>
    </body>
    </html>
    """)


@app.get("/favicon.ico")
async def favicon():
    from fastapi.responses import Response
    return Response(status_code=204)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}
