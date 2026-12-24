"""PERSON 2 TOOL: Read-only tool to inspect JSONL and SQLite pipeline metrics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.simulator.metrics_generator import read_records_jsonl


def read_metrics(
    metrics_path: Path | None = None,
    stage: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read-only tool to retrieve pipeline metrics."""
    if run_id and LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_metrics WHERE run_id = ? ORDER BY id DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        if rows:
            return [dict(r) for r in rows]

    target = metrics_path or (
        config.METRICS_DIR / "metrics.jsonl"
        if (config.METRICS_DIR / "metrics.jsonl").exists()
        else config.DEFAULT_METRICS_PATH
    )
    records = read_records_jsonl(target)
    if stage:
        records = [r for r in records if str(r.get("stage", "")).lower() == stage.lower()]
    return records[-limit:]
