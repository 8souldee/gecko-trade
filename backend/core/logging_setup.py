"""
Gecko Trade — Structured Logging with Automatic Secret Redaction.
Prevents API keys, bearer tokens, PINs, or TOTP secrets from ever reaching logs.
"""
from __future__ import annotations

import logging
import re
import sys
from typing import Pattern

_REDACT_PATTERNS: tuple[tuple[Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z_-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"AQ\.[0-9A-Za-z_-]{16,}"), "[REDACTED_AUTH_KEY]"),
    (re.compile(r"([?&](?:key|token|api_key)=)[^&\s'\"]+"), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"((?:x-goog-api-key|x-api-key|authorization)['\"]?\s*[:=]\s*['\"]?)[^'\"\s,}]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"((?:password|pin|totp|secret)['\"]?\s*[:=]\s*['\"]?)[^'\"\s,}]+", re.IGNORECASE), r"\1[REDACTED]"),
)


def redact_secrets(text: str) -> str:
    out = str(text)
    for pat, repl in _REDACT_PATTERNS:
        out = pat.sub(repl, out)
    return out


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            clean = redact_secrets(rendered)
            if clean != rendered:
                record.msg = clean
                record.args = ()
        except Exception:
            record.msg = "[LOG_FORMAT_ERROR]"
            record.args = ()
        return True


def setup_logging(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("gecko")
    if logger.handlers:
        logger.setLevel(getattr(logging, level.upper(), logging.INFO))
        return logger
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    )
    handler.addFilter(SecretRedactingFilter())
    logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    return logger
