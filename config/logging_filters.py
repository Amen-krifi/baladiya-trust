"""Logging helpers with secret and personal-data redaction."""

import logging
import re

_SENSITIVE_PATTERNS = [
    re.compile(r"(?i)(authorization|bearer|token|secret|password|private_key)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)\b(cin|national_id)\s*[:=]\s*[^\s,;]+"),
]


class RedactingFilter(logging.Filter):
    """Mask sensitive tokens, passwords, and national IDs in log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            msg = record.msg
            for pattern in _SENSITIVE_PATTERNS:
                msg = pattern.sub(r"\1=[REDACTED]", msg)
            record.msg = msg
        return True
