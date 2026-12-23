"""Read-only tool to inspect JSONL pipeline metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def read_metrics(
    metrics_path: Path = config.DEFAULT_METRICS_PATH,
    stage: str | None = None,
    pipeline: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Retrieve pipeline metrics from a JSONL file without modifying any state."""
    path = Path(metrics_path)
    if limit <= 0 or not path.exists() or not path.is_file():
        return []

    results: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue

            if stage and record.get("stage") != stage:
                continue
            if pipeline and record.get("pipeline") != pipeline:
                continue

            ts = record.get("timestamp")
            if start_time and (not isinstance(ts, str) or ts < start_time):
                continue
            if end_time and (not isinstance(ts, str) or ts > end_time):
                continue

            results.append(record)
            if len(results) >= limit:
                break

    return results
