from __future__ import annotations

import json
from typing import Any

from loguru import logger
from sqlalchemy import create_engine, text

from app.config import settings
from app.utils.cache import CACHE_TTL, cache

engine = create_engine(
    settings.db_url,
    pool_size=5,
    max_overflow=5,
    pool_recycle=3600,
    pool_pre_ping=True,
)


def ensure_tables():
    """确保所有必要的数据库表已创建"""
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS session_meta (
                    session_id VARCHAR(100) PRIMARY KEY,
                    pinned TINYINT DEFAULT 0,
                    custom_title VARCHAR(255),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                )
            """))
        logger.info("数据库表已确认")
    except Exception as e:
        logger.error("创建数据库表失败: {}", e)


def save_conversation(
    session_id: str,
    query: str,
    answer: str,
    tools_used: list[dict] | None = None,
    execution_time: int | None = None,
    token_usage: int | None = None,
) -> int | None:
    """保存对话记录到 agent_logs 表，自动创建 session_meta"""
    if not session_id:
        logger.warning("session_id 为空，跳过保存")
        return None
    try:
        with engine.begin() as conn:
            result = conn.execute(
                text(
                    "INSERT INTO agent_logs (session_id, query, answer, tools_used, execution_time, token_usage) "
                    "VALUES (:session_id, :query, :answer, :tools_used, :execution_time, :token_usage)"
                ),
                {
                    "session_id": session_id,
                    "query": query,
                    "answer": answer,
                    "tools_used": json.dumps(tools_used, ensure_ascii=False) if tools_used else None,
                    "execution_time": execution_time,
                    "token_usage": token_usage,
                },
            )
            # 首次创建此 session 时自动插入 session_meta
            conn.execute(
                text(
                    "INSERT IGNORE INTO session_meta (session_id, custom_title) VALUES (:sid, :title)"
                ),
                {"sid": session_id, "title": query[:255]},
            )
            log_id = result.lastrowid
            # 新消息写入后失效会话列表缓存
            cache.delete("sessions", "list")
            logger.debug("对话记录已保存: id={}, session={}", log_id, session_id)
            return log_id
    except Exception as e:
        logger.error("保存对话记录失败: {}", e)
        return None


def query_sessions(limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    """查询所有会话列表，置顶优先，按最新消息时间倒序（带 Redis 缓存 10s）"""
    cached = cache.get("sessions", "list")
    if cached is not None:
        return cached
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT al.session_id, "
                    "COALESCE(sm.custom_title, SUBSTRING_INDEX(GROUP_CONCAT(al.query ORDER BY al.created_at ASC), ',', 1)) AS title, "
                    "COALESCE(sm.pinned, 0) AS pinned, "
                    "MIN(al.created_at) AS created_at, MAX(al.created_at) AS updated_at "
                    "FROM agent_logs al "
                    "LEFT JOIN session_meta sm ON sm.session_id = al.session_id "
                    "WHERE al.session_id IS NOT NULL AND al.session_id != '' "
                    "GROUP BY al.session_id "
                    "ORDER BY pinned DESC, updated_at DESC LIMIT :lim OFFSET :off"
                ),
                {"lim": limit, "off": offset},
            )
            result = [dict(row._mapping) for row in rows]
            cache.set("sessions", "list", result, ttl=CACHE_TTL)
            return result
    except Exception as e:
        logger.error("查询会话列表失败: {}", e)
        return []


def pin_session(session_id: str, pinned: bool) -> bool:
    """设置会话置顶状态"""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE session_meta SET pinned = :pinned WHERE session_id = :sid"),
                {"pinned": 1 if pinned else 0, "sid": session_id},
            )
        return True
    except Exception as e:
        logger.error("置顶会话失败: {}", e)
        return False


def rename_session(session_id: str, title: str) -> bool:
    """重命名会话标题"""
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE session_meta SET custom_title = :title WHERE session_id = :sid"),
                {"title": title[:255], "sid": session_id},
            )
        return True
    except Exception as e:
        logger.error("重命名会话失败: {}", e)
        return False


def query_conversations(
    session_id: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """查询对话历史"""
    try:
        with engine.connect() as conn:
            if session_id:
                rows = conn.execute(
                    text(
                        "SELECT * FROM agent_logs WHERE session_id = :session_id ORDER BY created_at DESC LIMIT :lim OFFSET :off"
                    ),
                    {"session_id": session_id, "lim": limit, "off": offset},
                )
            else:
                rows = conn.execute(
                    text("SELECT * FROM agent_logs ORDER BY created_at DESC LIMIT :lim OFFSET :off"),
                    {"lim": limit, "off": offset},
                )
            results = [dict(row._mapping) for row in rows]
            for row in results:
                if isinstance(row.get("tools_used"), str):
                    row["tools_used"] = json.loads(row["tools_used"])
            return results
    except Exception as e:
        logger.error("查询对话历史失败: {}", e)
        return []


def delete_conversations(session_id: str) -> bool:
    """删除指定 session_id 的所有对话记录"""
    try:
        with engine.begin() as conn:
            result = conn.execute(
                text("DELETE FROM agent_logs WHERE session_id = :session_id"),
                {"session_id": session_id},
            )
        count = result.rowcount
        logger.info("已删除 {} 条对话记录, session={}", count, session_id)
        return True
    except Exception as e:
        logger.error("删除对话记录失败: {}", e)
        return False


def delete_session(session_id: str) -> bool:
    """删除整个会话（对话记录 + 元数据）"""
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM agent_logs WHERE session_id = :sid"), {"sid": session_id})
            conn.execute(text("DELETE FROM session_meta WHERE session_id = :sid"), {"sid": session_id})
        logger.info("已删除会话: {}", session_id)
        return True
    except Exception as e:
        logger.error("删除会话失败: {}", e)
        return False
