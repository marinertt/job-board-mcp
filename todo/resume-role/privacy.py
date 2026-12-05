"""Best-effort deterministic redaction for structured user content."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)),
    ("government_id", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "birth_date",
        re.compile(
            r"(?i)\b(?:date of birth|birth date|dob)\s*[:=]\s*"
            r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})"
        ),
    ),
    (
        "street_address",
        re.compile(
            r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){0,5}"
            r"(?:street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct)\b",
            re.I,
        ),
    ),
    (
        "personal_profile",
        re.compile(
            r"https?://(?:www\.)?(?:linkedin\.com/in/[A-Za-z0-9_.-]+/?|"
            r"github\.com/[A-Za-z0-9_.-]+/?(?![A-Za-z0-9_.-]|/[A-Za-z0-9_.-]))",
            re.I,
        ),
    ),
    (
        "phone",
        re.compile(r"(?<!\w)(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\w)"),
    ),
    (
        "credential",
        re.compile(
            r"(?i)\b(?:password|passwd|secret|api[_ -]?key|access[_ -]?token|"
            r"refresh[_ -]?token|recovery[_ -]?code)\b\s*[:=]\s*[^\s,;]+"
        ),
    ),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    (
        "known_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{20,})\b"),
    ),
)


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Redact recognizable sensitive patterns without retaining their values."""
    counts: Counter[str] = Counter()
    redacted = text
    for category, pattern in _PATTERNS:
        redacted, count = pattern.subn("[REDACTED]", redacted)
        if count:
            counts[category] += count
    return redacted, dict(counts)


def redact_value(value: Any) -> tuple[Any, dict[str, int]]:
    """Recursively redact strings while preserving JSON-compatible structure."""
    counts: Counter[str] = Counter()

    def visit(item: Any) -> Any:
        if isinstance(item, str):
            cleaned, found = redact_text(item)
            counts.update(found)
            return cleaned
        if isinstance(item, list):
            return [visit(child) for child in item]
        if isinstance(item, dict):
            return {key: visit(child) for key, child in item.items()}
        return item

    return visit(value), dict(counts)
