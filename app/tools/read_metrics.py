"""Read-only tool to inspect JSONL and SQLite pipeline metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection


def read_metrics(
    metrics_path: Path | None = None,
    stage: str | None = None,
    pipeline: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Retrieve pipeline metrics from SQLite or a JSONL file without modifying state."""
    if limit <= 0:
        return []

    if run_id and LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_metrics WHERE run_id = ? ORDER BY id DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        if rows:
            return [dict(r) for r in rows]

    path = Path(
        metrics_path
        or (
            config.METRICS_DIR / "metrics.jsonl"
            if (config.METRICS_DIR / "metrics.jsonl").exists()
            else config.DEFAULT_METRICS_PATH
        )
    )
    if not path.exists() or not path.is_file():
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

            if stage and str(record.get("stage", "")).lower() != stage.lower():
                continue
            if pipeline and record.get("pipeline") != pipeline:
                continue

            ts = record.get("timestamp")
            if start_time and (not isinstance(ts, str) or ts < start_time):
                continue
            if end_time and (not isinstance(ts, str) or ts > end_time):
                continue

            results.append(record)

    return results[-limit:]
