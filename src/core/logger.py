import datetime
import logging
import os
import sys
from collections import deque

from src.core.config import ROOT_DIR

_LOG_FMT = "%(asctime)s [%(levelname)s] %(message)s"
_LOG_DATE_FMT = "%Y-%m-%d %H:%M:%S"

logger = logging.getLogger("runninghub")


class _ColoredFormatter(logging.Formatter):
    _RESET = "\033[0m"
    _COLORS = {
        logging.DEBUG: "\033[90m",
        logging.INFO: "\033[36m",
        logging.WARNING: "\033[33m",
        logging.ERROR: "\033[1;31m",
        logging.CRITICAL: "\033[1;35m",
    }

    def format(self, record: logging.LogRecord) -> str:
        color = self._COLORS.get(record.levelno, self._RESET)
        full_msg = super().format(record)
        tag = f"[{record.levelname}]"
        return full_msg.replace(tag, f"{color}{tag}{self._RESET}", 1)


class _PanelHandler(logging.Handler):
    """将日志写入 deque，供 DashboardUI 渲染。"""

    def __init__(self, buffer: deque, ui_refresh_cb, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._buffer = buffer
        self._refresh_cb = ui_refresh_cb

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            msg = record.getMessage()
            self._buffer.append(f"  {ts} [{record.levelname}] {msg}")
            self._refresh_cb()
        except Exception:
            pass  # 日志 handler 内部不应抛出异常以防死循环


def setup_logger(log_level: str, log_file: str) -> tuple[logging.Handler, logging.Handler | None]:
    """配置 logger，返回 (console_handler, file_handler)。"""
    level_map = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
    }
    level = level_map.get(log_level.upper(), logging.INFO)
    logger.setLevel(level)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(_ColoredFormatter(fmt=_LOG_FMT, datefmt=_LOG_DATE_FMT))
    logger.addHandler(console_handler)

    file_handler = None
    if log_file:
        log_path = os.path.join(ROOT_DIR, log_file)
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter(fmt=_LOG_FMT, datefmt=_LOG_DATE_FMT))
        logger.addHandler(file_handler)

    return console_handler, file_handler
