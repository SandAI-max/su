from __future__ import annotations

import functools
import hashlib
import json
from typing import Any, Callable

from loguru import logger

from app.config import settings

try:
    import redis as redis_py

    _client: redis_py.Redis | None = redis_py.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    _client.ping()
    logger.info("Redis 连接成功: {}", settings.redis_url)
except Exception as e:
    _client = None
    logger.warning("Redis 不可用（缓存降级为跳过）: {}", e)


CACHE_TTL = 300  # 全缓存统一过期时间（5分钟）


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


class RedisCache:
    """Redis 缓存封装，连接失败时静默降级"""

    def __init__(self, client: redis_py.Redis | None):
        self._client = client

    def get(self, region: str, key: str) -> Any | None:
        if self._client is None:
            return None
        try:
            raw = self._client.get(f"{region}:{key}")
            if raw is None:
                return None
            return json.loads(raw)
        except Exception:
            return None

    def set(self, region: str, key: str, value: Any, ttl: int) -> None:
        if self._client is None:
            return
        try:
            raw = json.dumps(value, ensure_ascii=False, default=str)
            self._client.setex(f"{region}:{key}", ttl, raw)
        except Exception as e:
            logger.warning("Redis set 失败: {}", e)

    def delete(self, region: str, key: str) -> None:
        if self._client is None:
            return
        try:
            self._client.delete(f"{region}:{key}")
        except Exception:
            pass

    def scan(self, region: str, match: str = "*", count: int = 100) -> list[str]:
        """扫描某个 region 下所有匹配的 key，返回完整 key 名（含 region 前缀）"""
        if self._client is None:
            return []
        keys: list[str] = []
        try:
            cursor = 0
            while True:
                cursor, batch = self._client.scan(cursor, match=f"{region}:{match}", count=count)
                keys.extend(batch)
                if cursor == 0:
                    break
        except Exception:
            pass
        return keys

    def raw_get(self, key: str) -> str | None:
        """直接获取原始值（不经过 JSON 解析），key 为完整 Redis key"""
        if self._client is None:
            return None
        try:
            return self._client.get(key)
        except Exception:
            return None

    def invalidate_region(self, region: str) -> None:
        """清空整个缓存区域"""
        if self._client is None:
            return
        try:
            cursor = 0
            while True:
                cursor, keys = self._client.scan(cursor, match=f"{region}:*", count=100)
                if keys:
                    self._client.delete(*keys)
                if cursor == 0:
                    break
            logger.info("已清空缓存区域: {}", region)
        except Exception as e:
            logger.warning("清空缓存区域失败: {}", e)


cache = RedisCache(_client)


def cached(
    region: str,
    ttl: int = CACHE_TTL,
    key_func: Callable | None = None,
) -> Callable:
    """缓存装饰器

    用法:
        @cached(region="rag", ttl=CACHE_TTL)
        def search(self, query: str) -> list[dict]:
            ...

        @cached(region="sessions", ttl=CACHE_TTL, key_func=lambda: "list")
        def query_sessions():
            ...
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if key_func is not None:
                raw_key = key_func(*args, **kwargs)
            else:
                raw_key = _md5(str(args) + str(kwargs))
            cached_val = cache.get(region, raw_key)
            if cached_val is not None:
                return cached_val
            result = func(*args, **kwargs)
            cache.set(region, raw_key, result, ttl)
            return result
        return wrapper
    return decorator
