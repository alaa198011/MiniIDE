"""Logging, uncaught-exception reporting and bug-report information (no Qt required)."""
from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable, Optional

from . import __version__

LOGGER_NAME = "miniide"
LOG_FILE_NAME = "miniide.log"
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def log_dir(windows: bool = sys.platform.startswith("win")) -> Path:
    """Per-user folder for log files (``%LOCALAPPDATA%\\MiniIDE\\logs`` / ``~/.local/state/miniide``)."""
    if windows:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "MiniIDE" / "logs"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "miniide"


def setup_logging(path: Optional[Path] = None, level: Optional[int] = None, console: bool = True) -> Path:
    """Send ``miniide.*`` log records to a rotating file (and stderr).  Safe to call repeatedly.

    The level is INFO unless the ``MINIIDE_LOG_LEVEL`` environment variable says otherwise
    (e.g. ``MINIIDE_LOG_LEVEL=DEBUG``).
    """
    path = Path(path) if path else log_dir() / LOG_FILE_NAME
    if level is None:
        level = getattr(logging, os.environ.get("MINIIDE_LOG_LEVEL", "INFO").upper(), logging.INFO)
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):               # replace, never stack, our own handlers
        if getattr(handler, "_miniide", False):
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(_FORMAT)
    handlers: list[logging.Handler] = []
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(path, maxBytes=512 * 1024, backupCount=3, encoding="utf-8"))
    except OSError as e:                                # read-only home, etc.: log to stderr only
        print(f"miniide: cannot write log file {path}: {e}", file=sys.stderr)
    if console and sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    for handler in handlers:
        handler.setFormatter(formatter)
        handler._miniide = True                          # type: ignore[attr-defined]
        logger.addHandler(handler)
    logger.info("MiniIDE %s starting (Python %s, %s)", __version__, platform.python_version(), platform.platform())
    return path


def install_excepthook(report: Optional[Callable[[str], None]] = None) -> None:
    """Log every uncaught exception (main thread, worker threads and Qt slots).

    ``report`` receives the formatted traceback so the GUI can tell the user something went wrong.
    """
    logger = logging.getLogger(LOGGER_NAME)
    reporting = threading.Event()                        # one dialog at a time, no dialog storms

    def handle(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        logger.critical("Uncaught exception:\n%s", text)
        if report is not None and not reporting.is_set():
            reporting.set()
            try:
                report(text)
            except Exception:                            # the reporter itself must never crash the handler
                logger.exception("error reporter failed")
            finally:
                reporting.clear()

    sys.excepthook = handle
    threading.excepthook = lambda args: handle(args.exc_type, args.exc_value, args.exc_traceback)


def diagnostic_info(toolchain_text: str = "") -> str:
    """Text to paste into a bug report."""
    lines = [
        f"MiniIDE {__version__}",
        f"Python {platform.python_version()} ({platform.python_implementation()}) on {platform.platform()}",
    ]
    try:
        import PySide6
        from PySide6 import QtCore

        lines.append(f"PySide6 {PySide6.__version__}, Qt {QtCore.qVersion()}")
    except ImportError:
        lines.append("PySide6 not importable")
    if toolchain_text:
        lines += ["", "Toolchain:", toolchain_text]
    lines += ["", f"Log file: {log_dir() / LOG_FILE_NAME}"]
    return "\n".join(lines)
