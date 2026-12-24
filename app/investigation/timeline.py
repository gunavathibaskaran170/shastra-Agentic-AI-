"""Incident timeline reconstruction."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def build_timeline(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order retrieved evidence into a chronological incident timeline."""
    events = []
    for item in evidence:
        if item.get("retrieved") is not True or not item.get("timestamp"):
            continue
        try:
            timestamp = datetime.fromisoformat(str(item["timestamp"]).replace("Z", "+00:00"))
        except (ValueError, AttributeError, TypeError):
            continue
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        events.append((timestamp, {
            "timestamp": item["timestamp"],
            "event": item["observation"],
            "evidence_ids": [item["evidence_id"]],
        }))
    return [event for _, event in sorted(events, key=lambda entry: entry[0])]
