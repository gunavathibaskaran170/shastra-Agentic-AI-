"""Evidence collection for an incident signal."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Any

from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.simulator.metrics_generator import utc_now_iso
from app.tools.read_changes import read_changes
from app.tools.read_dependencies import read_dependencies
from app.tools.read_incidents import read_past_incidents
from app.tools.read_logs import read_logs
from app.tools.read_metrics import read_metrics

try:
    from app.security.masking import mask_record, mask_sensitive_text
except ImportError:
    mask_record = None
    mask_sensitive_text = None


def collect_evidence(
    signal: dict[str, Any], trace: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Collect structured, masked evidence items from read-only tools."""
    incident_id = str(signal.get("incident_id", "INC-UNKNOWN"))
    run_id = signal.get("run_id")
    evidence: list[dict[str, Any]] = []

    def add_item(
        source_type: str,
        source_record_id: str,
        timestamp: str,
        observation: str,
        relevance: str,
        record: dict[str, Any],
    ) -> str:
        ev_id = f"EV{len(evidence) + 1:03d}"
        evidence.append(
            {
                "evidence_id": ev_id,
                "incident_id": incident_id,
                "source_type": source_type,
                "source_record_id": source_record_id,
                "timestamp": timestamp,
                "observation": observation,
                "relevance": relevance,
                "retrieved": True,
                "record": record,
            }
        )
        return ev_id

    # 1. Logs & Shipment Events
    if trace is not None:
        trace.append({"step": "tool_called", "source_type": "logs"})
    log_ids: list[str] = []
    try:
        logs = read_logs(run_id=run_id, limit=50)
        abnormal_logs = [
            l for l in logs
            if str(l.get("level", l.get("log_level", ""))).upper() in ("WARNING", "ERROR", "CRITICAL")
        ]
        for raw_log in (abnormal_logs or logs)[-5:]:
            rec = mask_record(raw_log) if mask_record is not None else raw_log
            msg = str(rec.get("message", rec.get("description", "")))
            if mask_sensitive_text is not None:
                msg = mask_sensitive_text(msg)
            ev_id = add_item(
                source_type="logs",
                source_record_id=str(rec.get("event_id", rec.get("source_record_id", "LOG"))),
                timestamp=str(rec.get("timestamp") or utc_now_iso()),
                observation=msg,
                relevance="Direct operational log/event symptom",
                record=rec,
            )
            log_ids.append(ev_id)
        if trace is not None:
            trace.append({"step": "evidence_retrieved" if log_ids else "missing_data", "source_type": "logs", "evidence_ids": log_ids})
    except Exception:
        if trace is not None:
            trace.append({"step": "tool_error", "source_type": "logs"})

    # 2. Metrics
    if trace is not None:
        trace.append({"step": "tool_called", "source_type": "metrics"})
    metric_ids: list[str] = []
    try:
        metrics = read_metrics(run_id=run_id, pipeline=signal.get("pipeline"), limit=10)
        for raw_met in metrics[-3:]:
            met = mask_record(raw_met) if mask_record is not None else raw_met
            err_rate = float(met.get("error_rate", 0.0) or 0.0)
            lat = float(met.get("processing_latency_ms", 0.0) or 0.0)
            delayed = int(met.get("delayed_shipments", 0) or 0)
            if err_rate > 0 or lat > 400 or delayed > 0 or not run_id:
                ev_id = add_item(
                    source_type="metrics",
                    source_record_id=str(met.get("metric_id", f"MET-{met.get('stage', 'STAGE')}")),
                    timestamp=str(met.get("timestamp") or utc_now_iso()),
                    observation=f"Stage {met.get('stage')}: latency={lat}ms, error_rate={err_rate}, delayed={delayed}",
                    relevance="Quantitative stage performance deviation",
                    record=met,
                )
                metric_ids.append(ev_id)
        if trace is not None:
            trace.append({"step": "evidence_retrieved" if metric_ids else "missing_data", "source_type": "metrics", "evidence_ids": metric_ids})
    except Exception:
        if trace is not None:
            trace.append({"step": "tool_error", "source_type": "metrics"})

    # 3. Recent Changes
    if trace is not None:
        trace.append({"step": "tool_called", "source_type": "changes"})
    change_ids: list[str] = []
    try:
        for raw_chg in read_changes()[:2]:
            chg = mask_record(raw_chg) if mask_record is not None else raw_chg
            ev_id = add_item(
                source_type="changes",
                source_record_id=str(chg.get("change_id", "CHG")),
                timestamp=str(chg.get("timestamp") or utc_now_iso()),
                observation=f"{chg.get('service')}: {chg.get('summary')}",
                relevance="Recent deployment or configuration change",
                record=chg,
            )
            change_ids.append(ev_id)
        if trace is not None:
            trace.append({"step": "evidence_retrieved" if change_ids else "missing_data", "source_type": "changes", "evidence_ids": change_ids})
    except Exception:
        if trace is not None:
            trace.append({"step": "tool_error", "source_type": "changes"})

    # 4. Dependencies & Past Incidents (for trace completeness and context)
    for source, tool in (("dependencies", read_dependencies), ("incidents", read_past_incidents)):
        if trace is not None:
            trace.append({"step": "tool_called", "source_type": source})
        try:
            res = tool()
            records = [res] if isinstance(res, dict) else (res or [])
            ids: list[str] = []
            for raw_rec in records[:2]:
                if not isinstance(raw_rec, dict) or not raw_rec:
                    continue
                rec = mask_record(raw_rec) if mask_record is not None else raw_rec
                serialized = json.dumps(rec, sort_keys=True, ensure_ascii=False)
                src_id = str(
                    rec.get("incident_id")
                    or rec.get("id")
                    or f"{source}:{sha256(serialized.encode()).hexdigest()[:16]}"
                )
                obs = rec.get("observation") or rec.get("description") or (
                    mask_sensitive_text(serialized) if mask_sensitive_text is not None else serialized
                )
                ev_id = add_item(
                    source_type=source,
                    source_record_id=src_id,
                    timestamp=str(rec.get("timestamp") or utc_now_iso()),
                    observation=str(obs),
                    relevance="Context for investigation",
                    record=rec,
                )
                ids.append(ev_id)
            if trace is not None:
                trace.append({"step": "evidence_retrieved" if ids else "missing_data", "source_type": source, "evidence_ids": ids})
        except Exception:
            if trace is not None:
                trace.append({"step": "tool_error", "source_type": source})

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
