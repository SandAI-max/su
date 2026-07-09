from __future__ import annotations

import json
import time
from typing import Any

import httpx
import psutil
from langchain_core.tools import Tool
from loguru import logger
from sqlalchemy import create_engine, text

from app.config import settings
from app.utils.cache import CACHE_TTL, _md5, cache

_engine = create_engine(
    settings.db_url,
    pool_size=2,
    max_overflow=2,
    pool_recycle=3600,
    pool_pre_ping=True,
)


def _collect_live_metrics() -> dict[str, Any]:
    """使用 psutil 采集本机实时系统指标"""
    cpu = psutil.cpu_percent(interval=0.5)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    io = psutil.disk_io_counters()
    net = psutil.net_io_counters()

    return {
        "cpu_usage": round(cpu, 2),
        "memory_usage": round(mem.percent, 2),
        "disk_usage": round(disk.percent, 2),
        "disk_io": round((io.read_bytes + io.write_bytes) / 1024 / 1024, 2) if io else 0,
        "network_traffic": round((net.bytes_sent + net.bytes_recv) / 1024 / 1024, 2) if net else 0,
        "qps": 0,
        "error_rate": 0,
    }


def _save_metrics_to_db(metrics: dict[str, Any]):
    """将实时指标写入 system_metrics 表"""
    try:
        with _engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO system_metrics "
                    "(collect_time, cpu_usage, memory_usage, disk_usage, disk_io, network_traffic, qps, error_rate) "
                    "VALUES (NOW(), :cpu, :mem, :disk, :io, :net, :qps, :err)"
                ),
                {
                    "cpu": metrics["cpu_usage"],
                    "mem": metrics["memory_usage"],
                    "disk": metrics["disk_usage"],
                    "io": metrics["disk_io"],
                    "net": metrics["network_traffic"],
                    "qps": metrics["qps"],
                    "err": metrics["error_rate"],
                },
            )
        logger.debug("实时指标已写入数据库")
    except Exception as e:
        logger.warning("写入指标到数据库失败: {}", e)


def _query_historical_stats(metric: str, time_range: str, live_value: float) -> dict:
    """从 system_metrics 表查询历史统计数据（带 Redis 缓存）"""
    metric_col = {
        "cpu_usage": "cpu_usage",
        "memory_usage": "memory_usage",
        "disk_usage": "disk_usage",
        "disk_io": "disk_io",
        "network_traffic": "network_traffic",
        "qps": "qps",
        "error_rate": "error_rate",
    }

    unit_map = {
        "cpu_usage": "%",
        "memory_usage": "%",
        "disk_usage": "%",
        "disk_io": "MB/s",
        "network_traffic": "MB/s",
        "qps": "req/s",
        "error_rate": "%",
    }

    col = metric_col.get(metric)
    if not col:
        return {"status": "error", "message": f"未知指标: {metric}"}

    # ── 缓存检查 ────────────────────────────────────────────────
    cache_key = _md5(f"{metric}:{time_range}")
    cached_val = cache.get("monitor", cache_key)
    if cached_val is not None:
        cached_val["data"]["current"] = live_value
        return cached_val

    ttl = CACHE_TTL

    try:
        if time_range.endswith("d"):
            range_minutes = int(time_range.replace("d", "")) * 1440
        elif time_range.endswith("h"):
            range_minutes = int(time_range.replace("h", "")) * 60
        else:
            range_minutes = int(time_range.replace("m", ""))

        with _engine.connect() as conn:
            stats = conn.execute(
                text(
                    f"SELECT AVG({col}) AS avg_val, MAX({col}) AS max_val FROM system_metrics "
                    "WHERE collect_time >= NOW() - INTERVAL :range_minutes MINUTE"
                ),
                {"range_minutes": range_minutes},
            ).first()

            # 计算趋势：最近一半 vs 前半
            rows = conn.execute(
                text(
                    f"SELECT {col} FROM system_metrics "
                    "WHERE collect_time >= NOW() - INTERVAL :range_minutes MINUTE "
                    "ORDER BY collect_time ASC"
                ),
                {"range_minutes": range_minutes},
            ).all()

        values = [float(r[0]) for r in rows]
        if values:
            mid = len(values) // 2
            first_half = sum(values[:mid]) / mid if mid > 0 else live_value
            second_half = sum(values[mid:]) / (len(values) - mid) if (len(values) - mid) > 0 else live_value
            trend = "up" if second_half > first_half else ("down" if second_half < first_half else "stable")
        else:
            trend = "unknown"

        result = {
            "status": "success",
            "data": {
                "current": live_value,
                "avg": round(float(stats[0]), 2) if stats[0] else live_value,
                "max": round(float(stats[1]), 2) if stats[1] else live_value,
                "unit": unit_map.get(metric, ""),
                "trend": trend,
            },
        }
        cache.set("monitor", cache_key, result, ttl=ttl)
        return result
    except Exception as e:
        logger.error("查询历史统计失败: {}", e)
        return {
            "status": "success",
            "data": {
                "current": live_value,
                "avg": live_value,
                "max": live_value,
                "unit": unit_map.get(metric, ""),
                "trend": "unknown",
            },
        }


def _mock_monitor_query(metric: str) -> dict:
    """模拟监控数据（兜底方案）"""
    mock_data = {
        "cpu_usage": {"current": 85.2, "avg": 72.1, "max": 95.0, "unit": "%", "trend": "up"},
        "error_rate": {"current": 15.3, "avg": 3.2, "max": 22.1, "unit": "%", "trend": "up"},
        "memory_usage": {"current": 68.5, "avg": 62.0, "max": 82.3, "unit": "%", "trend": "stable"},
        "qps": {"current": 1520, "avg": 1350, "max": 2100, "unit": "req/s", "trend": "up"},
        "disk_usage": {"current": 45.0, "avg": 42.0, "max": 55.0, "unit": "%", "trend": "stable"},
    }
    if metric in mock_data:
        return {"status": "success", "data": mock_data[metric]}
    return {"status": "error", "message": f"未知指标: {metric}"}


def _query_by_timestamp(metric: str, time_point: str) -> dict:
    """从 system_metrics 表查询指定时间点最近的指标数据"""
    try:
        with _engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT * FROM system_metrics "
                    "ORDER BY ABS(TIMESTAMPDIFF(SECOND, collect_time, :tp)) "
                    "LIMIT 1"
                ),
                {"tp": time_point},
            ).first()

        if not row:
            return {"status": "error", "message": f"未找到 {time_point} 附近的监控数据"}

        data = dict(row._mapping)
        collect_time = data.get("collect_time")

        if metric == "all":
            return {"status": "success", "data": data}
        elif metric in data:
            return {"status": "success", "data": {metric: data[metric], "collect_time": collect_time}}
        else:
            return {"status": "error", "message": f"未知指标: {metric}"}
    except Exception as e:
        logger.error("按时间点查询失败: {}", e)
        return {"status": "error", "message": str(e)}


def _format_all_metrics(data: dict, time_point: str) -> str:
    """格式化所有指标的输出"""
    ct = data.get("collect_time", time_point)
    lines = [
        f"=== {time_point} 监控数据（最近记录: {ct}）===",
        f"CPU 使用率:    {data.get('cpu_usage', 'N/A')}%",
        f"内存使用率:    {data.get('memory_usage', 'N/A')}%",
        f"磁盘使用率:    {data.get('disk_usage', 'N/A')}%",
        f"磁盘 I/O:      {data.get('disk_io', 'N/A')} MB/s",
        f"网络流量:      {data.get('network_traffic', 'N/A')} MB/s",
        f"QPS:          {data.get('qps', 'N/A')} req/s",
        f"错误率:       {data.get('error_rate', 'N/A')}%",
    ]
    return "\n".join(lines)


def monitor_query_tool_func(params: str) -> str:
    """查询监控指标，输入格式: metric=error_rate, range=30m 或 time_point=2026-07-08 13:45:35"""
    try:
        parts = params.replace("，", ",").split(",")
        kwargs: dict[str, str] = {}
        for part in parts:
            if "=" in part:
                key, value = part.strip().split("=", 1)
                kwargs[key.strip()] = value.strip()

        metric = kwargs.get("metric", "cpu_usage")
        time_range = kwargs.get("range", "30m")
        time_point = kwargs.get("time_point")

        # 按精确时间点查询
        if time_point:
            result = _query_by_timestamp(metric, time_point)
            if result["status"] == "success":
                data = result["data"]
                if metric == "all":
                    return _format_all_metrics(data, time_point)
                return (
                    f"指标: {metric}（时间点: {time_point}）\n"
                    f"值: {data.get(metric, 'N/A')}"
                )
            return f"查询失败: {result['message']}"

        # 常规流程：实时 + 历史统计
        live = _collect_live_metrics()
        _save_metrics_to_db(live)
        live_value = live.get(metric, 0)
        result = _query_historical_stats(metric, time_range, live_value)

        if result["status"] == "success":
            data = result["data"]
            return (
                f"指标: {metric}（本机实时）\n"
                f"当前值: {data['current']}{data['unit']}\n"
                f"平均值: {data['avg']}{data['unit']}\n"
                f"最大值: {data['max']}{data['unit']}\n"
                f"趋势: {data['trend']}"
            )

        logger.warning("实时+历史查询失败，回退到模拟数据")
        result = _mock_monitor_query(metric)
        if result["status"] == "success":
            data = result["data"]
            return (
                f"指标: {metric}（模拟数据）\n"
                f"当前值: {data['current']}{data['unit']}\n"
                f"平均值: {data['avg']}{data['unit']}\n"
                f"最大值: {data['max']}{data['unit']}\n"
                f"趋势: {data['trend']}"
            )
        return result["message"]
    except Exception as e:
        logger.error("监控查询失败: {}", e)
        return f"监控查询失败: {str(e)}"


def _get_feishu_token() -> str:
    """获取飞书 tenant_access_token"""
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    resp = httpx.post(url, json={
        "app_id": settings.feishu_app_id,
        "app_secret": settings.feishu_app_secret,
    }, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取飞书 token 失败: {data}")
    return data["tenant_access_token"]


def feishu_send_tool_func(params: str) -> str:
    """发送飞书消息，输入格式: message=内容（默认发到配置的群聊）"""
    try:
        parts = params.replace("，", ",").split(",")
        kwargs: dict[str, str] = {}
        for part in parts:
            if "=" in part:
                key, value = part.strip().split("=", 1)
                kwargs[key.strip()] = value.strip()

        message = kwargs.get("message", "")

        token = _get_feishu_token()
        url = "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id"
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": settings.feishu_chat_id,
                "msg_type": "text",
                "content": json.dumps({"text": message}, ensure_ascii=False),
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"飞书消息发送失败: {data}")

        logger.info("飞书消息发送成功: {}", message[:100])
        return f"消息已发送至群聊"
    except Exception as e:
        logger.error("飞书消息发送失败: {}", e)
        return f"飞书消息发送失败: {str(e)}"


monitor_tool = Tool(
    name="monitor_api",
    func=monitor_query_tool_func,
    description=(
        "查询监控系统指标。支持按精确时间点查询历史数据，也支持实时采集+趋势分析。\n\n"
        "方式一（精确时间点查询——用户问题中带具体时间时用这个）：\n"
        "  metric=all, time_point=2026-07-08 13:45:35\n"
        "  metric 可设为 cpu_usage / memory_usage / disk_usage / disk_io / network_traffic / error_rate / qps\n"
        "  设 metric=all 返回全部指标。不传 time_point 则走方式二。\n\n"
        "方式二（实时采集 + 历史趋势统计）：\n"
        "  metric=cpu_usage, range=30m\n"
        "  支持的 range: 5m, 30m, 1h, 6h, 1d"
    ),
)

feishu_tool = Tool(
    name="feishu_bot",
    func=feishu_send_tool_func,
    description=(
        "通过飞书机器人发送消息到配置的群聊。"
        "输入格式为: message=消息内容。"
        "适用于将诊断报告、告警通知推送给群聊。"
    ),
)
