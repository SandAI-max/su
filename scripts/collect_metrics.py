"""后台指标采集脚本：每分钟用 psutil 采集系统指标写入 system_metrics 表"""

from __future__ import annotations

import time

import psutil
from loguru import logger
from sqlalchemy import create_engine, text

from app.config import settings

engine = create_engine(
    settings.db_url,
    pool_size=2,
    max_overflow=2,
    pool_recycle=3600,
    pool_pre_ping=True,
)


def collect() -> dict:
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


def save(metrics: dict) -> None:
    with engine.begin() as conn:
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


def cleanup():
    """删除 20 分钟前的旧数据"""
    with engine.begin() as conn:
        result = conn.execute(
            text("DELETE FROM system_metrics WHERE collect_time < NOW() - INTERVAL 20 MINUTE")
        )
        if result.rowcount > 0:
            logger.debug("已清理 {} 条旧数据", result.rowcount)


def ensure_table():
    """自动创建 system_metrics 表（如果不存在）"""
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS system_metrics (
                id INT AUTO_INCREMENT PRIMARY KEY,
                collect_time DATETIME NOT NULL,
                cpu_usage DECIMAL(5,2),
                memory_usage DECIMAL(5,2),
                disk_usage DECIMAL(5,2),
                disk_io DECIMAL(10,2),
                network_traffic DECIMAL(10,2),
                qps INT,
                error_rate DECIMAL(5,2),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))


def main():
    ensure_table()
    logger.info("指标采集后台进程启动，每分钟采集一次，仅保留近 20 分钟数据")
    while True:
        try:
            metrics = collect()
            save(metrics)
            cleanup()
            logger.debug("已写入指标: CPU={}%, MEM={}%", metrics["cpu_usage"], metrics["memory_usage"])
        except Exception as e:
            logger.error("采集或写入失败: {}", e)
        time.sleep(60)


if __name__ == "__main__":
    main()