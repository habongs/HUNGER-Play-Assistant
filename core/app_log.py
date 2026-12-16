"""Lightweight rotating local file logger for desktop & web companion processes.

Design rules:
  - Stdlib only (`logging.handlers.RotatingFileHandler`), zero external dependencies
  - Separate per-process log files (`desktop.log`, `web_api.log`) to avoid Windows
    cross-process rename lock errors (`WinError 32`) during log rotation
  - Strict privacy & safety: logs metadata, state transitions, timings, and exception
    tracebacks ONLY — never raw screen pixels, screenshots, or full inventory dumps
  - Silent NullHandler by default so unit tests never write to user AppData unless
    `setup_logging()` is explicitly called with a path
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
from typing import Callable

ROOT_LOGGER_NAME = "hunger_assistant"
MAX_BYTES = 2 * 1024 * 1024  # 2 MiB per file
BACKUP_COUNT = 3             # Up to 4 files (8 MiB max) per process

_INIT_LOCK = threading.Lock()
_CONFIGURED_FILES: dict[str, Path] = {}

# Ensure importing modules never trigger "No handlers could be found" warnings.
_root_logger = logging.getLogger(ROOT_LOGGER_NAME)
if not _root_logger.handlers:
    _root_logger.addHandler(logging.NullHandler())


def default_logs_dir(storage_dir_name: str = "HungerLocalAssistant") -> Path:
    base = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / storage_dir_name / "logs"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_logger(name: str = "") -> logging.Logger:
    if not name:
        return logging.getLogger(ROOT_LOGGER_NAME)
    if name.startswith(ROOT_LOGGER_NAME):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")


def setup_logging(
    channel: str = "desktop",
    *,
    log_dir: str | Path | None = None,
    level: int = logging.INFO,
    install_hooks: bool = True,
) -> Path:
    """Attach a RotatingFileHandler to the root assistant logger and return the log path."""
    safe_channel = "".join(ch for ch in (channel or "desktop") if ch.isalnum() or ch in ("_", "-")) or "desktop"
    target_dir = Path(log_dir) if log_dir is not None else default_logs_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / f"{safe_channel}.log"

    with _INIT_LOCK:
        logger = logging.getLogger(ROOT_LOGGER_NAME)
        logger.setLevel(level)
        logger.propagate = False

        # Avoid duplicate file handlers pointing to the exact same path
        resolved = str(log_path.resolve())
        already = any(
            isinstance(h, RotatingFileHandler) and str(Path(h.baseFilename).resolve()) == resolved
            for h in logger.handlers
        )
        if not already:
            handler = RotatingFileHandler(
                log_path,
                maxBytes=MAX_BYTES,
                backupCount=BACKUP_COUNT,
                encoding="utf-8",
                delay=True,
            )
            handler.setLevel(level)
            handler.setFormatter(
                logging.Formatter(
                    fmt="%(asctime)s [%(levelname)s] [%(threadName)s] %(name)s: %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S",
                )
            )
            logger.addHandler(handler)
            _CONFIGURED_FILES[safe_channel] = log_path

        if install_hooks:
            _install_exception_hooks(logger)

    logger.info("=== HUNGER Assistant logger initialized (channel=%s, pid=%s) ===", safe_channel, os.getpid())
    return log_path


def _install_exception_hooks(logger: logging.Logger) -> None:
    prev_sys_hook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_sys_hook(exc_type, exc_value, exc_tb)
            return
        logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, exc_tb))
        prev_sys_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = _sys_hook

    if hasattr(threading, "excepthook"):
        prev_thread_hook = threading.excepthook

        def _thread_hook(args):
            if issubclass(args.exc_type, SystemExit):
                return
            tname = getattr(args.thread, "name", "unknown")
            logger.error(
                "Uncaught worker thread exception (thread=%s)",
                tname,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
            if prev_thread_hook is not None:
                prev_thread_hook(args)

        threading.excepthook = _thread_hook


def install_tk_exception_hook(root, logger: logging.Logger | None = None) -> None:
    """Route unhandled Tkinter callback exceptions into the rotating file log."""
    log = logger or get_logger("tk")
    orig: Callable | None = getattr(root, "report_callback_exception", None)

    def _report(exc_type, exc_val, exc_tb):
        log.error("Unhandled Tk callback exception", exc_info=(exc_type, exc_val, exc_tb))
        if orig is not None:
            try:
                orig(exc_type, exc_val, exc_tb)
            except Exception:
                pass

    root.report_callback_exception = _report


def close_file_handlers() -> None:
    """Flush and close all rotating file handlers (useful in tests / clean shutdown)."""
    with _INIT_LOCK:
        logger = logging.getLogger(ROOT_LOGGER_NAME)
        for h in list(logger.handlers):
            if isinstance(h, RotatingFileHandler):
                try:
                    h.flush()
                    h.close()
                finally:
                    logger.removeHandler(h)
        _CONFIGURED_FILES.clear()
