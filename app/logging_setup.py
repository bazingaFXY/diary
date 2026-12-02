from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import get_settings

_CONFIGURED = False


def setup_logging() -> None:
    """Configure app + audit loggers with rotating files (50MB x 10)."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    settings = get_settings()
    log_dir = Path(settings.data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Main application log
    app_handler = RotatingFileHandler(
        log_dir / "diary.log",
        maxBytes=50 * 1024 * 1024,
        backupCount=10,
        encoding="utf-8",
    )
    app_handler.setFormatter(fmt)
    app_handler.setLevel(logging.INFO)

    # Dedicated audit trail (same rotation policy)
    audit_handler = RotatingFileHandler(
        log_dir / "audit.log",
        maxBytes=50 * 1024 * 1024,
        backupCount=10,
        encoding="utf-8",
    )
    audit_handler.setFormatter(fmt)
    audit_handler.setLevel(logging.INFO)

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    console.setLevel(logging.INFO)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    root.addHandler(app_handler)
    root.addHandler(console)

    audit = logging.getLogger("diary.audit")
    audit.setLevel(logging.INFO)
    audit.propagate = False
    audit.handlers.clear()
    audit.addHandler(audit_handler)
    audit.addHandler(console)  # also mirror to docker stdout
    # keep a copy in main diary.log for one-place grepping
    audit.addHandler(app_handler)

    # Quiet noisy libs
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    _CONFIGURED = True
    logging.getLogger("diary").info(
        "logging ready dir=%s maxBytes=50MB backupCount=10 files=diary.log,audit.log",
        log_dir,
    )


def get_audit_logger() -> logging.Logger:
    return logging.getLogger("diary.audit")


def audit(action: str, **fields: object) -> None:
    """Write a structured audit line: action=... key=value ..."""
    parts = [f"action={action}"]
    for key, value in fields.items():
        if value is None:
            continue
        text = str(value).replace("\n", "\\n")
        if " " in text or "=" in text:
            text = f'"{text}"'
        parts.append(f"{key}={text}")
    get_audit_logger().info(" ".join(parts))
