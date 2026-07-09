from __future__ import annotations

import json
import sys
from pathlib import Path

from loguru import logger

from app.config import settings

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)


def setup_logger() -> None:
    logger.remove()

    # 控制台输出 (带颜色)
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <7}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "<level>{message}</level>",
        enqueue=True,
    )

    # 文件输出 (JSON 格式, 方便日志采集)
    logger.add(
        LOG_DIR / "agent_{time:YYYY-MM-DD}.log",
        level=settings.log_level,
        format="{message}",
        rotation="00:00",
        retention="30 days",
        compression="gz",
        enqueue=True,
        serialize=True,
    )

    logger.info("Logger initialized, level={}", settings.log_level)
