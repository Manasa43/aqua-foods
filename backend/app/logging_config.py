"""
Centralized structured logging, sensitive data redaction, and request correlation.
Provides independent rotating log files for the web server (logs/web.log)
and background worker (logs/worker.log) to prevent Windows file lock collisions.
"""

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

try:
    from flask import g, has_request_context
except ImportError:
    has_request_context = lambda: False  # noqa: E731
    g = None


# Patterns for redacting sensitive secrets from all log output
SENSITIVE_PATTERNS = [
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9_\-\.]+"), r"\1[REDACTED]"),
    (
        re.compile(r'(?i)(["\']?(?:access_token|refresh_token|client_secret|password|secret|token)["\']?\s*[:=]\s*["\']?)([^"\'\s,;]+)(["\']?)'),
        r"\1[REDACTED]\3",
    ),
    (re.compile(r"(?i)(password=)[^& \t\n\r]+"), r"\1[REDACTED]"),
]


class SensitiveDataRedactor(logging.Filter):
    """Filter that redacts tokens, credentials, and passwords from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self.redact(v) if isinstance(v, str) else v for v in record.args)
        return True

    @staticmethod
    def redact(text: str) -> str:
        if not isinstance(text, str):
            return text
        sanitized = text
        for pattern, replacement in SENSITIVE_PATTERNS:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized


class RequestIdFilter(logging.Filter):
    """Injects current request correlation ID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        req_id = "-"
        if has_request_context() and g is not None:
            req_id = getattr(g, "request_id", "-")
        record.request_id = req_id
        return True


def setup_logging(
    app_name: str = "web",
    log_level: Optional[str] = None,
    log_dir: Optional[str] = None,
) -> logging.Logger:
    """
    Configure root logging with secret redaction, request correlation,
    console output, and process-isolated rotating file output.
    """
    resolved_level_name = (log_level or os.getenv("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, resolved_level_name, logging.INFO)

    target_dir = log_dir or os.getenv("LOG_DIR", "logs")
    log_path = Path(target_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    filename = f"{app_name}.log"
    file_dest = log_path / filename

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Avoid adding duplicate handlers on multiple calls
    existing_handler_names = {getattr(h, "_aquafoods_name", None) for h in root_logger.handlers}

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] [req: %(request_id)s] %(name)s: %(message)s"
    )

    redactor = SensitiveDataRedactor()
    req_filter = RequestIdFilter()

    if "console" not in existing_handler_names:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        console_handler.addFilter(req_filter)
        console_handler.addFilter(redactor)
        console_handler._aquafoods_name = "console"
        root_logger.addHandler(console_handler)

    file_handler_id = f"file_{app_name}"
    if file_handler_id not in existing_handler_names:
        try:
            file_handler = RotatingFileHandler(
                str(file_dest),
                maxBytes=10 * 1024 * 1024,  # 10 MB
                backupCount=5,
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(req_filter)
            file_handler.addFilter(redactor)
            file_handler._aquafoods_name = file_handler_id
            root_logger.addHandler(file_handler)
        except Exception as exc:
            root_logger.warning("Could not initialize file log handler at %s: %s", file_dest, exc)

    return root_logger

