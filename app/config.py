from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # DashScope (阿里云通义千问)
    dashscope_api_key: str = ""

    # 数据库
    db_url: str = "mysql+pymysql://root:your_db_password@localhost:3306/enterprise"

    # Redis
    redis_url: str = "redis://:your_redis_password@localhost:6379/0"

    # ChromaDB
    chroma_host: str = "http://localhost:8001"

    # 日志
    log_level: str = "INFO"

    # Agent
    max_tool_retries: int = 2

    # 飞书机器人
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_chat_id: str = ""

    # 服务
    port: int = 8000


settings = Settings()
