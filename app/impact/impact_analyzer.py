"""Unified Operational Impact Analyzer across Order Pipeline, Revenue, and Logistics.

Strictly read-only and evidence-grounded:
- Never fabricates affected counts, revenue amounts, hubs, or shipments.
- Explicitly distinguishes confirmed zero impact from unknown/unavailable impact.
- Separates revenue processing disruption from confirmed monetary loss.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.logistics.impact_analyzer import analyze_incident_impact as analyze_logistics_impact
from app.simulator.metrics_generator import utc_now_iso


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _read_jsonl_safe(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    rows.append(parsed)
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return rows


def _metric_obj(value: int | float | None, status: str, **extra: Any) -> dict[str, Any]:
    obj: dict[str, Any] = {"value": value, "status": status}
    obj.update(extra)
    return obj


def _determine_category(
    signal: dict[str, Any] | None,
    diagnosis: dict[str, Any] | None,
    is_logistics_db_incident: bool,
    evidence: list[dict[str, Any]],
) -> str:
    if is_logistics_db_incident:
        return "LOGISTICS"

    sig = signal or {}
    diag = diagnosis or {}
    stage = str(sig.get("pipeline_stage") or sig.get("stage") or "").lower()
    anomaly_type = str(sig.get("anomaly_type") or "").lower()
    pipeline_name = str(sig.get("pipeline") or "").lower()
    domain = str(diag.get("classification", {}).get("failure_domain") or "").upper()
    claim = str(diag.get("root_cause", {}).get("claim") or "").lower()

    if "logistics" in pipeline_name or "hub" in anomaly_type or "shipment" in anomaly_type:
        return "LOGISTICS"
    if stage == "calculate_revenue" or "revenue" in anomaly_type or "revenue" in claim:
        return "REVENUE"
    for item in evidence:
        rec = item.get("record", {}) if isinstance(item, dict) else {}
        if isinstance(rec, dict) and str(rec.get("processing_stage", "")).lower() == "calculate_revenue":
            if str(rec.get("log_level", "")).upper() in ("ERROR", "CRITICAL"):
                return "REVENUE"
    if domain in ("SCHEMA", "DATA_QUALITY", "DATA_PIPELINE", "SQL", "API", "INFRASTRUCTURE", "APPLICATION"):
        return "ORDER_PIPELINE"
    return "ORDER_PIPELINE"


def _extract_order_and_revenue_from_evidence(
    evidence: list[dict[str, Any]],
    signal: dict[str, Any] | None,
) -> dict[str, Any]:
    """Extract factual order and revenue pipeline metrics from retrieved evidence and signal."""
    orders_received: int | None = None
    orders_processed: int | None = None
    orders_failed: int | None = None
    orders_rejected: int | None = None
    revenue_received: int | None = None
    revenue_calculated: int | None = None
    revenue_failed: int | None = None
    revenue_not_stored: int | None = None
    known_revenue_amount: float | None = None
    affected_stages: list[str] = []
    transform_failures = 0
    storage_failures = 0
    cited_evidence_ids: list[str] = []

    sig = signal or {}
    sig_stage = sig.get("pipeline_stage") or sig.get("stage")
    if isinstance(sig_stage, str) and sig_stage.strip():
        affected_stages.append(sig_stage.strip())

    for item in evidence:
        if not isinstance(item, dict) or item.get("retrieved") is not True:
            continue
        ev_id = item.get("evidence_id")
        if isinstance(ev_id, str):
            cited_evidence_ids.append(ev_id)

        rec = item.get("record")
        if not isinstance(rec, dict):
            continue

        stage = rec.get("processing_stage") or rec.get("stage")
        level = str(rec.get("log_level") or rec.get("level") or "").upper()
        event_type = str(rec.get("event_type") or "").lower()
        msg = str(rec.get("message") or rec.get("error_details") or item.get("observation") or "").lower()

        if isinstance(stage, str) and stage.strip():
            if level in ("ERROR", "CRITICAL", "WARNING") or "fail" in msg or "error" in msg or "timeout" in msg:
                if stage.strip() not in affected_stages:
                    affected_stages.append(stage.strip())

        if stage == "transform" and (level in ("ERROR", "CRITICAL") or "fail" in msg):
            transform_failures += 1
        if stage == "store" and (level in ("ERROR", "CRITICAL") or "fail" in msg):
            storage_failures += 1

        # Metrics records
        if "rows_processed" in rec and isinstance(rec["rows_processed"], (int, float)):
            rp = int(rec["rows_processed"])
            if stage in ("ingest", None):
                orders_received = max(orders_received or 0, rp) if rp > 0 else orders_received
            if stage == "store":
                orders_processed = rp if orders_processed is None else max(orders_processed, rp)
            if stage == "calculate_revenue":
                revenue_calculated = rp if revenue_calculated is None else max(revenue_calculated, rp)

        if "total_orders_received" in rec and isinstance(rec["total_orders_received"], (int, float)):
            tor = int(rec["total_orders_received"])
            if tor > 0:
                orders_received = max(orders_received or 0, tor)

        if "total_orders_processed" in rec and isinstance(rec["total_orders_processed"], (int, float)):
            top = int(rec["total_orders_processed"])
            orders_processed = top if orders_processed is None else max(orders_processed, top)

        if "failed_orders" in rec and isinstance(rec["failed_orders"], (int, float)):
            fo = int(rec["failed_orders"])
            orders_failed = fo if orders_failed is None else max(orders_failed, fo)
            if stage == "calculate_revenue":
                revenue_failed = fo if revenue_failed is None else max(revenue_failed, fo)

        if "rejected_orders" in rec and isinstance(rec["rejected_orders"], (int, float)):
            ro = int(rec["rejected_orders"])
            orders_rejected = ro if orders_rejected is None else max(orders_rejected, ro)

        if "total_amount" in rec and isinstance(rec["total_amount"], (int, float)):
            known_revenue_amount = round((known_revenue_amount or 0.0) + float(rec["total_amount"]), 2)

        if "revenue" in event_type and level in ("ERROR", "CRITICAL"):
            revenue_failed = (revenue_failed or 0) + 1

    return {
        "orders_received": orders_received,
        "orders_processed": orders_processed,
        "orders_failed": orders_failed,
        "orders_rejected": orders_rejected,
        "revenue_received": revenue_received,
        "revenue_calculated": revenue_calculated,
        "revenue_failed": revenue_failed,
        "revenue_not_stored": revenue_not_stored,
        "known_revenue_amount": known_revenue_amount,
        "affected_stages": affected_stages,
        "transform_failures": transform_failures,
        "storage_failures": storage_failures,
        "evidence_ids": list(dict.fromkeys(cited_evidence_ids)),
    }


def _read_orders_db_snapshot(orders_db_path: Path) -> dict[str, Any] | None:
    if not orders_db_path.exists():
        return None
    try:
        with sqlite3.connect(orders_db_path) as conn:
            conn.row_factory = sqlite3.Row
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            snapshot: dict[str, Any] = {}
            if "order_stream_state" in tables:
                row = conn.execute("SELECT * FROM order_stream_state WHERE id = 1").fetchone()
                if row:
                    snapshot["stream_state"] = dict(row)
            if "processed_orders" in tables:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt, COALESCE(SUM(total_amount), 0.0) AS rev FROM processed_orders"
                ).fetchone()
                if row:
                    snapshot["processed_count"] = int(row["cnt"])
                    snapshot["processed_revenue"] = round(float(row["rev"]), 2)
            return snapshot if snapshot else None
    except sqlite3.Error:
        return None


def analyze_unified_impact(
    incident_id: str,
    signal: dict[str, Any] | None = None,
    diagnosis: dict[str, Any] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    db_path: Path = LOGISTICS_DB_PATH,
    orders_db_path: Path = config.DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Analyze operational impact across Order Pipeline, Revenue, and Logistics.

    Returns a dictionary containing the canonical ``impact`` payload plus
    optional logistics projection details when applicable.
    """
    if not isinstance(incident_id, str) or not incident_id.strip():
        raise ValueError("A valid incident_id is required")

    ev_list = [e for e in (evidence or []) if isinstance(e, dict) and e.get("retrieved") is True]
    limitations: list[str] = []

    # Check whether this incident exists in logistics.db
    logistics_row: dict[str, Any] | None = None
    if db_path.exists():
        try:
            with get_connection(db_path) as conn:
                row = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
                if row:
                    logistics_row = dict(row)
        except sqlite3.Error:
            pass

    if signal is None and logistics_row is not None:
        signal = {
            "incident_id": logistics_row["incident_id"],
            "run_id": logistics_row["run_id"],
            "timestamp": logistics_row["timestamp"],
            "severity_hint": logistics_row["severity"],
            "anomaly_type": logistics_row["anomaly_type"],
            "pipeline_stage": logistics_row["affected_component"],
            "affected_hub": logistics_row["affected_hub"],
            "description": logistics_row["description"],
        }

    category = _determine_category(signal, diagnosis, logistics_row is not None, ev_list)
    severity = (
        (diagnosis or {}).get("classification", {}).get("severity")
        or (signal or {}).get("severity_hint")
        or (logistics_row or {}).get("severity")
        or "UNKNOWN"
    )

    extracted = _extract_order_and_revenue_from_evidence(ev_list, signal)
    affected_stages = list(extracted["affected_stages"])
    evidence_ids = list(extracted["evidence_ids"])

    # Order pipeline metrics
    orders_received = extracted["orders_received"]
    orders_processed = extracted["orders_processed"]
    orders_failed = extracted["orders_failed"]
    orders_rejected = extracted["orders_rejected"]

    no_evidence_order_counts = (
        orders_received is None
        and orders_processed is None
        and orders_failed is None
        and orders_rejected is None
    )
    sig_source = str((signal or {}).get("source", "")).lower()
    is_stream_signal = sig_source in (
        "fault_injected_demo",
        "local_synthetic_demo",
        "live_order_stream",
        "order_stream",
        "command_center",
    )

    if category in ("ORDER_PIPELINE", "REVENUE") and no_evidence_order_counts:
        db_snap = _read_orders_db_snapshot(orders_db_path)
        if db_snap and "stream_state" in db_snap:
            st = db_snap["stream_state"]
            is_live_or_matching_stream = bool(st.get("running")) or is_stream_signal
            if is_live_or_matching_stream and st.get("active_fault") and st.get("active_fault") != "none":
                orders_received = int(st.get("events_received", 0))
                orders_processed = int(st.get("events_processed", 0))
                orders_failed = int(st.get("events_failed", 0))
                orders_rejected = int(st.get("events_rejected", 0))

    affected_orders_val: int | None = None
    affected_orders_status = "UNKNOWN"
    if category == "LOGISTICS":
        affected_orders_val = None
        affected_orders_status = "NOT_APPLICABLE"
    elif orders_failed is not None or orders_rejected is not None:
        affected_orders_val = (orders_failed or 0) + (orders_rejected or 0)
        affected_orders_status = "ZERO" if affected_orders_val == 0 else "CONFIRMED"
    elif orders_received is not None and orders_processed is not None and orders_received >= orders_processed:
        affected_orders_val = orders_received - orders_processed
        affected_orders_status = "ZERO" if affected_orders_val == 0 else "ESTIMATED"
    else:
        limitations.append("Order failure/rejection counts are not present in retrieved evidence.")

    # Revenue impact: never conflate processing disruption with confirmed monetary loss
    rev_disruption = (
        category == "REVENUE"
        or "calculate_revenue" in affected_stages
        or (extracted["revenue_failed"] or 0) > 0
        or (orders_failed or 0) > 0
        or (orders_rejected or 0) > 0
    )
    if category == "LOGISTICS":
        revenue_impact = _metric_obj(None, "NOT_APPLICABLE", currency="USD", disruption_detected=False)
    elif extracted["known_revenue_amount"] is not None:
        revenue_impact = _metric_obj(
            extracted["known_revenue_amount"],
            "CONFIRMED",
            currency="USD",
            disruption_detected=rev_disruption,
        )
    elif rev_disruption:
        revenue_impact = _metric_obj(
            None,
            "UNKNOWN",
            currency="USD",
            disruption_detected=True,
            note="Revenue processing disruption detected, but exact monetary loss cannot be established from available evidence.",
        )
        limitations.append(
            "Monetary revenue loss is UNKNOWN: evidence confirms processing disruption without per-order monetary values."
        )
    else:
        revenue_impact = _metric_obj(None, "UNKNOWN", currency="USD", disruption_detected=False)
        limitations.append("Insufficient evidence to determine revenue impact.")

    # Logistics impact
    affected_hubs: list[str] = []
    affected_shipments = _metric_obj(None, "NOT_APPLICABLE" if category != "LOGISTICS" else "UNKNOWN")
    logistics_details: dict[str, Any] = {}

    if logistics_row is not None:
        logistics_details = analyze_logistics_impact(incident_id, db_path=db_path)
        affected_hubs = logistics_details.get("affected_hubs", [])
        aff_count = int(logistics_details.get("affected_shipments", 0))
        affected_shipments = _metric_obj(
            aff_count,
            "ZERO" if aff_count == 0 else "CONFIRMED",
            total_in_run=logistics_details.get("total_shipments_in_run"),
            potential_sla_breaches=logistics_details.get("potential_sla_breaches"),
            average_delay_minutes=logistics_details.get("average_delay_minutes"),
        )
        if logistics_row.get("affected_component") and logistics_row["affected_component"] not in affected_stages:
            affected_stages.append(logistics_row["affected_component"])
    elif category == "LOGISTICS":
        if signal and signal.get("affected_hub"):
            affected_hubs = [str(signal["affected_hub"])]
        limitations.append("Logistics shipment database record not found for this incident; shipment counts are UNKNOWN.")

    if not ev_list and logistics_row is None:
        limitations.append("No retrieved evidence items were provided for impact calculation.")

    impact_payload: dict[str, Any] = {
        "incident_id": incident_id,
        "category": category,
        "severity": severity,
        "analyzed_at": utc_now_iso(),
        "affected_orders": _metric_obj(
            affected_orders_val,
            affected_orders_status,
            received=orders_received,
            processed=orders_processed,
            failed=orders_failed,
            rejected=orders_rejected,
            transformation_failures=extracted["transform_failures"] if category != "LOGISTICS" else None,
            storage_failures=extracted["storage_failures"] if category != "LOGISTICS" else None,
        ),
        "revenue_impact": revenue_impact,
        "affected_hubs": affected_hubs,
        "affected_shipments": affected_shipments,
        "affected_stages": affected_stages,
        "order_pipeline_details": {
            "total_orders_received": orders_received,
            "orders_processed": orders_processed,
            "orders_failed": orders_failed,
            "orders_rejected": orders_rejected,
            "transformation_failures": extracted["transform_failures"],
            "storage_failures": extracted["storage_failures"],
        },
        "revenue_details": {
            "revenue_records_received": orders_received,
            "revenue_records_calculated": extracted["revenue_calculated"],
            "revenue_calculation_failures": extracted["revenue_failed"],
            "revenue_records_not_stored": orders_failed,
            "processing_disruption": rev_disruption,
        },
        "logistics_details": logistics_details or None,
        "evidence": evidence_ids,
        "limitations": list(dict.fromkeys(limitations)),
    }

    return {
        "impact": impact_payload,
        # Preserve top-level logistics keys when available for backward compatibility
        **(
            {
                "affected_shipments": logistics_details.get("affected_shipments"),
                "total_shipments_in_run": logistics_details.get("total_shipments_in_run"),
                "potential_sla_breaches": logistics_details.get("potential_sla_breaches"),
                "average_delay_minutes": logistics_details.get("average_delay_minutes"),
                "affected_hubs": logistics_details.get("affected_hubs", []),
                "affected_routes": logistics_details.get("affected_routes", []),
                "what_if_scenarios": logistics_details.get("what_if_scenarios", []),
            }
            if logistics_details
            else {}
        ),
    }
