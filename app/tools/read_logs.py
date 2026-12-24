"""PERSON 2 TOOL: Read-only tool to inspect JSONL logs and logistics shipment events."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.security.masking import mask_record
from app.simulator.metrics_generator import read_records_jsonl


def read_logs(
    logs_path: Path | None = None,
    level: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read-only tool to retrieve masked log events and shipment events."""
    target = logs_path or (
        config.LOGS_DIR / "events.jsonl"
        if (config.LOGS_DIR / "events.jsonl").exists()
        else config.DEFAULT_LOGS_PATH
    )
    records = read_records_jsonl(target)
    if level:
        lvl = level.strip().upper()
        records = [r for r in records if str(r.get("log_level", r.get("level", ""))).upper() == lvl]
    if run_id:
        records = [r for r in records if r.get("run_id") == run_id]

    if run_id and LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            rows = conn.execute(
                """
                SELECT event_id, run_id, timestamp, stage, status, event_type, shipment_id, hub_id, payload_json
                FROM shipment_events WHERE run_id = ?
                ORDER BY sequence_number DESC LIMIT ?
                """,
                (run_id, limit),
            ).fetchall()
        for r in rows:
            payload = json.loads(r["payload_json"])
            records.append(
                {
                    "event_id": r["event_id"],
                    "run_id": r["run_id"],
                    "timestamp": r["timestamp"],
                    "service": f"logistics-{r['stage'].lower()}",
                    "level": "ERROR" if r["status"] in ("FAILED", "EXCEPTION") else ("WARNING" if r["status"] == "DELAYED" else "INFO"),
                    "message": payload.get("message", r["event_type"]),
                    "shipment_id": r["shipment_id"],
                    "hub_id": r["hub_id"],
                }
            )

    return mask_record(records[-limit:])
