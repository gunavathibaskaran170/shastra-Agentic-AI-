"""PERSON 2 MODULE: Evidence collection for an incident signal."""

from __future__ import annotations

from typing import Any

from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.simulator.metrics_generator import utc_now_iso
from app.tools.read_changes import read_changes
from app.tools.read_logs import read_logs
from app.tools.read_metrics import read_metrics


def collect_evidence(signal: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect structured, masked evidence items from read-only tools."""
    incident_id = str(signal.get("incident_id", "INC-UNKNOWN"))
    run_id = signal.get("run_id")
    evidence: list[dict[str, Any]] = []
    counter = 0

    def add_item(source_type: str, source_record_id: str, timestamp: str, observation: str, relevance: str) -> None:
        nonlocal counter
        counter += 1
        evidence.append(
            {
                "evidence_id": f"EV{counter:03d}",
                "incident_id": incident_id,
                "source_type": source_type,
                "source_record_id": source_record_id,
                "timestamp": timestamp,
                "observation": observation,
                "relevance": relevance,
                "retrieved": True,
            }
        )

    # 1. Logs & Shipment Events
    logs = read_logs(run_id=run_id, limit=50)
    abnormal_logs = [
        l for l in logs if str(l.get("level", l.get("log_level", ""))).upper() in ("WARNING", "ERROR", "CRITICAL")
    ]
    for log_item in (abnormal_logs or logs)[-5:]:
        add_item(
            source_type="logs",
            source_record_id=str(log_item.get("event_id", "LOG")),
            timestamp=str(log_item.get("timestamp", utc_now_iso())),
            observation=str(log_item.get("message", log_item.get("description", ""))),
            relevance="Direct operational log/event symptom",
        )

    # 2. Metrics
    metrics = read_metrics(run_id=run_id, limit=10)
    for met in metrics[-3:]:
        err_rate = met.get("error_rate", 0.0)
        lat = met.get("processing_latency_ms", 0.0)
        delayed = met.get("delayed_shipments", 0)
        if float(err_rate) > 0 or float(lat) > 400 or int(delayed) > 0:
            add_item(
                source_type="metrics",
                source_record_id=f"MET-{met.get('stage', 'STAGE')}",
                timestamp=str(met.get("timestamp", utc_now_iso())),
                observation=f"Stage {met.get('stage')}: latency={lat}ms, error_rate={err_rate}, delayed={delayed}",
                relevance="Quantitative stage performance deviation",
            )

    # 3. Recent Changes
    for chg in read_changes()[:2]:
        add_item(
            source_type="changes",
            source_record_id=str(chg.get("change_id", "CHG")),
            timestamp=str(chg.get("timestamp", utc_now_iso())),
            observation=f"{chg.get('service')}: {chg.get('summary')}",
            relevance="Recent deployment or configuration change",
        )

    # Persist to SQLite incident_evidence if incident exists in logistics.db
    if LOGISTICS_DB_PATH.exists() and evidence:
        with get_connection(LOGISTICS_DB_PATH) as conn:
            inc_exists = conn.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if inc_exists:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO incident_evidence
                    (evidence_id, incident_id, source_type, source_record_id, timestamp, observation, relevance, retrieved)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    [
                        (
                            e["evidence_id"],
                            e["incident_id"],
                            e["source_type"],
                            e["source_record_id"],
                            e["timestamp"],
                            e["observation"],
                            e["relevance"],
                        )
                        for e in evidence
                    ],
                )
                conn.commit()

    return evidence
