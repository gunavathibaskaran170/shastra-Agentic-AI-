"""PERSON 2 MODULE: Incident timeline reconstruction."""

from __future__ import annotations

from typing import Any


def build_timeline(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order retrieved evidence into a chronological incident timeline."""
    ordered = sorted(evidence, key=lambda item: str(item.get("timestamp", "")))
    return [
        {
            "timestamp": item["timestamp"],
            "event": item["observation"],
            "evidence_ids": [item["evidence_id"]],
        }
        for item in ordered
    ]
