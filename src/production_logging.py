"""Secret-safe structured JSON-lines production logging."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

SENSITIVE_MARKERS = (
    "password", "passwd", "apikey", "token", "secret", "authorization",
    "accountid", "chatid", "userid", "username", "email", "cookie",
    "sessionid", "privatekey", "credential",
)
TELEGRAM_URL = re.compile(r"(?i)(https?://api\.telegram\.org/bot)[^/\s]+")
BEARER_VALUE = re.compile(r"(?i)\bBearer\s+[^\s,;]+")
SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(\b(?:api[_-]?key|password|passwd|access[_-]?token|refresh[_-]?token|"
    r"account[_-]?id|chat[_-]?id|session[_-]?id|username|cookie)\b\s*[:=]\s*)[^\s,;]+"
)


def _sensitive_key(key: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return any(marker in normalized for marker in SENSITIVE_MARKERS)


def _redact(value: Any, sensitive_values: tuple[str, ...]) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): "[REDACTED]" if _sensitive_key(key)
            else _redact(item, sensitive_values)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item, sensitive_values) for item in value]
    text = str(value)
    for secret in sensitive_values:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    if isinstance(value, str):
        text = TELEGRAM_URL.sub(r"\1[REDACTED]", text)
        text = BEARER_VALUE.sub("Bearer [REDACTED]", text)
        text = SENSITIVE_ASSIGNMENT.sub(r"\1[REDACTED]", text)
        return text
    return "[REDACTED]" if text != str(value) else value


class JsonLineFormatter(logging.Formatter):
    def __init__(self, *, component: str, sensitive_values: Iterable[str] = ()) -> None:
        super().__init__()
        self.component = component
        self.sensitive_values = tuple(value for value in sensitive_values if value)

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "component": self.component,
            "event": getattr(record, "event", record.getMessage()),
            "details": getattr(record, "details", {}),
        }
        if record.exc_info:
            payload["exception"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(_redact(payload, self.sensitive_values), sort_keys=True)


def configure_production_logger(
    log_directory: str | Path,
    *,
    component: str,
    sensitive_values: Iterable[str] = (),
) -> logging.Logger:
    directory = Path(log_directory)
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"trade_alerts.production.{component}")
    for existing in logger.handlers:
        existing.close()
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.FileHandler(directory / "production.jsonl", encoding="utf-8")
    handler.setFormatter(JsonLineFormatter(component=component, sensitive_values=sensitive_values))
    logger.addHandler(handler)
    return logger


def log_event(logger: logging.Logger, event: str, **details: Any) -> None:
    logger.info(event, extra={"event": event, "details": details})
