"""PERSON 3 MODULE (Core Security Interface + Enhanced Masking): Data Masking.

Masks API keys, bearer tokens, passwords, quoted JSON credentials, emails,
and phone numbers before logs or evidence are passed to downstream AI
investigation or incident reports.
"""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(?:api[_-]?key|access[_-]?key|client[_-]?secret|auth[_-]?token|"
    r"secret|password|passwd|token|authorization)"
)

SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # JSON / quoted key-value secrets, e.g. {"api_key": "supersecret123"}
    (
        re.compile(
            r"(?i)([\"']?(?:api[_-]?key|access[_-]?key|client[_-]?secret|auth[_-]?token|"
            r"token|secret|password|passwd)[\"']?\s*[:=]\s*[\"'])([^\"']{4,})([\"'])"
        ),
        r"\1[REDACTED]\3",
    ),
    # Unquoted key-value secrets, e.g. api_key=sk-1234567890abcdef or password=abc12
    (
        re.compile(
            r"(?i)(api[_-]?key|access[_-]?key|client[_-]?secret|auth[_-]?token|"
            r"token|secret|password|passwd)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{4,})['\"]?"
        ),
        r"\1=[REDACTED]",
    ),
    # Bearer tokens
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    # OpenAI-style API keys
    (re.compile(r"\bsk-[A-Za-z0-9]{12,}\b"), "[REDACTED_API_KEY]"),
    # Emails
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    # Formatted phone numbers (e.g. +1-555-123-4567, (555) 123-4567, 555-123-4567)
    (
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-])?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)"),
        "[REDACTED_PHONE]",
    ),
    # Standalone 10-digit mobile numbers (avoids shorter IDs and timestamps)
    (re.compile(r"(?<!\w)[6-9]\d{9}(?!\w)"), "[REDACTED_PHONE]"),
)


def mask_sensitive_text(text: str) -> str:
    """Mask secrets, tokens, passwords, emails, and phone numbers in a text string."""
    masked = text
    for pattern, replacement in SECRET_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def mask_record(record: Any) -> Any:
    """Recursively mask sensitive keys and strings inside dicts and lists."""
    if isinstance(record, str):
        return mask_sensitive_text(record)
    if isinstance(record, list):
        return [mask_record(item) for item in record]
    if isinstance(record, dict):
        masked_dict: dict[Any, Any] = {}
        for key, value in record.items():
            if (
                isinstance(key, str)
                and _SENSITIVE_KEY_RE.search(key)
                and isinstance(value, str)
                and value
                and "[REDACTED" not in value
            ):
                if value.startswith("Bearer "):
                    masked_dict[key] = "Bearer [REDACTED]"
                else:
                    masked_dict[key] = "[REDACTED]"
            else:
                masked_dict[key] = mask_record(value)
        return masked_dict
    return record
