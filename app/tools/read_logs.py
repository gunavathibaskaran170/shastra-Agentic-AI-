"""Read-only tool to inspect JSONL pipeline logs and logistics shipment events."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.security.masking import mask_record


def read_logs(
    logs_path: Path | None = None,
    level: str | None = None,
    service: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    run_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Retrieve masked log events from a JSONL file and logistics shipment events."""
    if limit <= 0:
        return []

    path = Path(
        logs_path
        or (
            config.LOGS_DIR / "events.jsonl"
            if (config.LOGS_DIR / "events.jsonl").exists()
            else config.DEFAULT_LOGS_PATH
        )
    )

    target_level = level.strip().upper() if level else None
    results: list[dict[str, Any]] = []

    if path.exists() and path.is_file():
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

                rec_level = str(record.get("log_level", record.get("level", ""))).upper()
                if target_level and rec_level != target_level:
                    continue
                if service and record.get("service") != service:
                    continue
                if run_id and record.get("run_id") != run_id:
                    continue

                ts = record.get("timestamp")
                if start_time and (not isinstance(ts, str) or ts < start_time):
                    continue
                if end_time and (not isinstance(ts, str) or ts > end_time):
                    continue

                results.append(record)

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
            ev_level = (
                "ERROR"
                if r["status"] in ("FAILED", "EXCEPTION")
                else ("WARNING" if r["status"] == "DELAYED" else "INFO")
            )
            ev_service = f"logistics-{r['stage'].lower()}"
            if target_level and ev_level != target_level:
                continue
            if service and ev_service != service:
                continue
            results.append(
                {
                    "event_id": r["event_id"],
                    "run_id": r["run_id"],
                    "timestamp": r["timestamp"],
                    "service": ev_service,
                    "level": ev_level,
                    "message": payload.get("message", r["event_type"]),
                    "shipment_id": r["shipment_id"],
                    "hub_id": r["hub_id"],
                }
            )

    return mask_record(results[-limit:])
