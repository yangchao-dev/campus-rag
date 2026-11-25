"""loguru 日志封装，统一格式与落盘。"""

from __future__ import annotations

import sys

from loguru import logger as _logger

from app.core.config import get_settings

_configured = False


def _setup() -> None:
    global _configured
    if _configured:
        return

    settings = get_settings()
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    _logger.remove()
    _logger.add(
        sys.stderr,
        level=settings.log_level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | <cyan>{name}</cyan> - {message}",
        colorize=True,
    )
    _logger.add(
        log_dir / "campus_rag.log",
        level=settings.log_level,
        rotation="10 MB",
        retention="14 days",
        encoding="utf-8",
        enqueue=True,
    )
    _configured = True


def get_logger(name: str):
    """返回绑定模块名的 logger。"""
    _setup()
    return _logger.bind(module=name)
