"""PERSON 2 TOOL: Read-only tool to inspect past incidents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection


def read_past_incidents(past_incidents_dir: Path = config.PAST_INCIDENTS_DIR) -> list[dict[str, Any]]:
    """Read-only tool to retrieve historical incident records."""
    incidents: list[dict[str, Any]] = []
    if past_incidents_dir.exists():
        for file_path in sorted(past_incidents_dir.glob("*.json")):
            data = json.loads(file_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                incidents.extend(data)
            elif isinstance(data, dict):
                incidents.append(data)

    if LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            rows = conn.execute(
                "SELECT incident_id, timestamp, anomaly_type, severity, description FROM incidents ORDER BY timestamp DESC LIMIT 20"
            ).fetchall()
        incidents.extend(dict(r) for r in rows)

    return incidents
