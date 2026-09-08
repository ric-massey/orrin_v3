from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

# Honor the same override as paths.LOGS_DIR (kept import-free: this module is
# imported before sys.path setup in some entrypoints).
_env_logs = os.environ.get("ORRIN_LOGS_DIR")
_LOG_DIR = Path(_env_logs).resolve() if _env_logs else Path(__file__).parent.parent / "logs"
_LOG_FILE = _LOG_DIR / "orrin_runtime.log"

# Every logger is a child of this one and propagates to it, so the file handler
# is opened exactly ONCE per process. Attaching a RotatingFileHandler per logger
# name (the pre-2026-09-02 behavior) leaked one fd per name — a real life ended
# holding 218 handles on this file — and, worse, gave 218 handlers the same
# rollover target: on a Windows/drvfs tree a rename with open handles fails
# outright, so the first rotation past maxBytes would have corrupted the log.
_ROOT_NAME = "orrin"
_PREFIX = _ROOT_NAME + "."
_root_configured = False


class _StripRootPrefix(logging.Filter):
    """Render `orrin.brain.utils.x` as `brain.utils.x`.

    Loggers are reparented under `orrin.` purely so propagation reaches the one
    shared handler pair. Without this filter every log line would gain an
    `orrin.` prefix, breaking greps and the historical logs they run against.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith(_PREFIX):
            record.name = record.name[len(_PREFIX):]
        return True


def _configure_root() -> logging.Logger:
    """Build the one console+file handler pair the whole process shares."""
    global _root_configured
    root = logging.getLogger(_ROOT_NAME)
    if _root_configured:
        return root
    _root_configured = True

    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    strip = _StripRootPrefix()

    ch = logging.StreamHandler()
    ch.setLevel(logging.WARNING)
    ch.setFormatter(fmt)
    ch.addFilter(strip)
    root.addHandler(ch)

    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            _LOG_FILE,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        fh.addFilter(strip)
        root.addHandler(fh)
    except OSError:
        pass

    # Don't hand records up to the stdlib root logger — it has its own handlers
    # in some entrypoints and would double-print everything.
    root.propagate = False
    return root


def get_logger(name: str = "orrin") -> logging.Logger:
    """Return a logger that writes to the shared console+file handlers.

    The returned logger carries NO handlers of its own; records propagate to the
    single `orrin` parent, so the process holds one file descriptor on
    `orrin_runtime.log` no matter how many call sites ask for a logger.
    Emitted lines are unchanged: the `orrin.` reparenting prefix is stripped
    back off by `_StripRootPrefix` before formatting.
    """
    _configure_root()
    if name == _ROOT_NAME:
        return logging.getLogger(_ROOT_NAME)
    child = logging.getLogger(_PREFIX + name)
    child.propagate = True
    return child
