"""Structured log redaction filter and per-request secret registry (AU-R11)."""

from __future__ import annotations

import logging
import re
from contextvars import ContextVar

REDACTED = "[REDACTED]"

_STATIC_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]*"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"AQ\.[0-9A-Za-z_\-]{20,}"),
)

_registered_secrets: ContextVar[frozenset[str]] = ContextVar(
    "registered_secrets",
    default=frozenset(),
)
_EXCEPTION_FORMATTER = logging.Formatter()


def register_secret(value: str) -> None:
    """Register a raw secret string (>= 8 chars) for redaction in the current context."""
    if len(value) < 8:
        return
    _registered_secrets.set(_registered_secrets.get() | {value})


def redact(text: str) -> str:
    """Replace static credential patterns and registered secrets with [REDACTED]."""
    scrubbed = text
    for pattern in _STATIC_PATTERNS:
        scrubbed = pattern.sub(REDACTED, scrubbed)
    secrets = _registered_secrets.get()
    if secrets:
        for secret in sorted(secrets, key=len, reverse=True):
            scrubbed = scrubbed.replace(secret, REDACTED)
    return scrubbed


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs messages and exception tracebacks in place."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith("uvicorn.access") and isinstance(record.args, tuple):
            # uvicorn's AccessFormatter unpacks exactly these args (client, method,
            # path, http version, status), so redact them in place, never collapse.
            record.msg = redact(str(record.msg))
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
            return True

        message = record.getMessage()
        if record.exc_info:
            exc_text = _EXCEPTION_FORMATTER.formatException(record.exc_info)
            message = f"{message}\n{exc_text}"
        elif record.exc_text:
            message = f"{message}\n{record.exc_text}"

        record.msg = redact(message)
        record.args = None
        record.exc_info = None
        record.exc_text = None
        return True


def _attach_once(target: logging.Logger | logging.Handler) -> None:
    if not any(isinstance(f, RedactingFilter) for f in target.filters):
        target.addFilter(RedactingFilter())


def install_redaction() -> None:
    """Attach RedactingFilter idempotently to root and uvicorn loggers and handlers."""
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(logger_name)
        _attach_once(target)
        for handler in target.handlers:
            _attach_once(handler)
