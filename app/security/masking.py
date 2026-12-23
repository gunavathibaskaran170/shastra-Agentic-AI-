"""PERSON 3 MODULE (Core Security Interface + Baseline Masking): Data Masking.

Masks API keys, bearer tokens, passwords, and basic PII (emails/phones)
before logs or evidence are passed to downstream AI investigation or reports.

TODO (Person 3): Extend with custom organizational secret patterns and PII rules.
"""

from __future__ import annotations

import re
from typing import Any

SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{6,})['\"]?"), r"\1=[REDACTED]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{12,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
)


def mask_sensitive_text(text: str) -> str:
    """Mask secrets, tokens, passwords, and emails in a text string."""
    masked = text
    for pattern, replacement in SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def mask_record(record: Any) -> Any:
    """Recursively mask sensitive strings inside dicts and lists."""
    if isinstance(record, str):
        return mask_sensitive_text(record)
    if isinstance(record, list):
        return [mask_record(item) for item in record]
    if isinstance(record, dict):
        return {key: mask_record(value) for key, value in record.items()}
    return record
