"""Advisory-only, evidence-grounded Remediation Recommendation Engine.

Strictly ADVISORY_ONLY:
- Never executes commands or modifies production code, configuration, schemas, or shipments.
- Generates fault-specific remediation steps, risk assessments, validation checklists,
  and manual rollback plans grounded in diagnosis and retrieved evidence.
"""

from __future__ import annotations

from typing import Any

from app.simulator.metrics_generator import utc_now_iso


def _step(
    step_number: int,
    title: str,
    description: str,
    priority: str,
    target_component: str,
    evidence_ids: list[str],
) -> dict[str, Any]:
    return {
        "step_number": step_number,
        "title": title,
        "description": description,
        "priority": priority,
        "target_component": target_component,
        "evidence_ids": evidence_ids,
    }


def _risk(
    category: str,
    description: str,
    consequence: str,
    uncertainty: str,
    evidence_ids: list[str],
) -> dict[str, Any]:
    return {
        "category": category,
        "description": description,
        "consequence": consequence,
        "uncertainty": uncertainty,
        "evidence_ids": evidence_ids,
    }


def _check(check_id: str, description: str, verification_method: str) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "description": description,
        "verification_method": verification_method,
        "completed": False,
    }


def _rollback(step: int, description: str, verification: str) -> dict[str, Any]:
    return {
        "step": step,
        "description": description,
        "verification": verification,
        "manual_only": True,
    }


def _classify_fault_profile(
    signal: dict[str, Any],
    diagnosis: dict[str, Any],
    impact_data: dict[str, Any],
) -> str:
    domain = str(diagnosis.get("classification", {}).get("failure_domain") or "UNKNOWN").upper()
    rc_status = str(diagnosis.get("root_cause", {}).get("status") or "UNKNOWN").upper()
    claim = str(diagnosis.get("root_cause", {}).get("claim") or "").lower()
    anomaly = str(signal.get("anomaly_type") or "").lower()
    category = str(impact_data.get("category") or "").upper()

    if rc_status == "UNKNOWN" and domain == "UNKNOWN":
        return "INSUFFICIENT_EVIDENCE"
    if category == "LOGISTICS":
        if "hub" in anomaly or "congestion" in claim or "capacity" in claim:
            return "LOGISTICS_HUB"
        if "vehicle" in anomaly or "breakdown" in claim:
            return "LOGISTICS_VEHICLE"
        if "route" in anomaly or "delay" in claim:
            return "LOGISTICS_ROUTE"
        if domain == "API" or "api" in anomaly or "timeout" in claim:
            return "API_TIMEOUT"
        if domain == "DATA_QUALITY" or "invalid" in anomaly:
            return "INVALID_DATA"
        return "LOGISTICS_GENERAL"
    if domain == "SCHEMA" or "missing" in claim or "column" in claim:
        return "MISSING_COLUMN"
    if domain == "DATA_QUALITY" or "invalid" in claim or "currency" in claim:
        return "INVALID_DATA"
    if domain == "API" or "timeout" in claim or "504" in claim:
        return "API_TIMEOUT"
    if domain in ("SQL", "INFRASTRUCTURE") or "database" in claim or "connection" in claim:
        return "DB_OR_INFRA"
    if category == "REVENUE" or "revenue" in claim:
        return "REVENUE_FAILURE"
    if domain == "DATA_PIPELINE" or "latency" in anomaly or "slow" in anomaly:
        return "PIPELINE_LATENCY"
    return "PIPELINE_GENERAL"


def generate_remediation(
    signal: dict[str, Any] | None,
    diagnosis: dict[str, Any] | None,
    evidence: list[dict[str, Any]] | None,
    confidence: int | float | None,
    impact: dict[str, Any] | None,
) -> dict[str, Any]:
    """Generate a strictly ADVISORY_ONLY remediation recommendation package."""
    sig = signal or {}
    diag = diagnosis or {}
    ev_list = [e for e in (evidence or []) if isinstance(e, dict) and e.get("retrieved") is True]
    impact_wrapper = impact or {}
    impact_data = impact_wrapper.get("impact", impact_wrapper) if isinstance(impact_wrapper, dict) else {}

    incident_id = (
        diag.get("incident_id")
        or sig.get("incident_id")
        or impact_data.get("incident_id")
        or "INC-UNKNOWN"
    )
    root_cause_obj = diag.get("root_cause", {})
    root_cause_claim = root_cause_obj.get("claim") or "Diagnosis not available."
    cited_ids: list[str] = [
        str(eid) for eid in (root_cause_obj.get("evidence_ids") or []) if isinstance(eid, str)
    ]
    if not cited_ids:
        cited_ids = [str(e["evidence_id"]) for e in ev_list[:5] if isinstance(e.get("evidence_id"), str)]

    resolved_confidence = confidence if confidence is not None else root_cause_obj.get("confidence")
    limitations: list[str] = list(diag.get("missing_information") or [])
    for lim in impact_data.get("limitations") or []:
        if lim not in limitations:
            limitations.append(lim)

    if not diag:
        limitations.append("Root-cause diagnosis was not provided; recommendations are limited to diagnostic checks.")
    if not ev_list:
        limitations.append("No retrieved evidence items were supplied; confidence in targeted remediation is reduced.")

    profile = _classify_fault_profile(sig, diag, impact_data)
    stages = impact_data.get("affected_stages") or [sig.get("pipeline_stage") or "unknown_stage"]
    primary_stage = str(stages[0]) if stages else "unknown_stage"
    uncertainty_note = (
        f"Confidence is {resolved_confidence}% with {len(limitations)} noted limitation(s)."
        if resolved_confidence is not None
        else "Confidence score unavailable; verify evidence manually before acting."
    )

    steps: list[dict[str, Any]] = []
    risks: list[dict[str, Any]] = []
    validation: list[dict[str, Any]] = []
    rollback: list[dict[str, Any]] = []

    if profile == "MISSING_COLUMN":
        steps = [
            _step(1, "Inspect upstream source schema", "Compare incoming payload fields against the expected order schema contract (check for missing required columns such as customer_region).", "CRITICAL", primary_stage, cited_ids),
            _step(2, "Identify and restore missing field mapping", "Verify the upstream serializer/producer version and restore the dropped column mapping in a staging branch.", "HIGH", "upstream_serializer", cited_ids),
            _step(3, "Validate schema contract before reprocessing", "Run schema contract validation on sample records and reprocess quarantined/failed orders once verified.", "HIGH", "validate", cited_ids),
        ]
        risks = [
            _risk("DATA_INTEGRITY", "Backfilling missing region/column values with defaults may skew regional analytics.", "Downstream aggregations could misattribute orders if defaults are used.", uncertainty_note, cited_ids),
            _risk("DOWNSTREAM_PIPELINE", "Reprocessing without schema alignment will repeat transform failures.", "Continued zero-throughput or elevated rejection rates.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-SCHEMA-01", "Verify required schema columns (e.g., customer_region) are present in incoming payloads.", "Run scripts/validate_data.py or inspect validate stage logs."),
            _check("VAL-PIPE-01", "Confirm transform and store stages succeed with 0 schema errors.", "Check pipeline_metrics error_rate == 0 and processed order count increases."),
        ]
        rollback = [
            _rollback(1, "Revert the upstream serializer/mapping change to the last known good schema version.", "Confirm schema version matches baseline contract."),
            _rollback(2, "Preserve original incident evidence and quarantine logs before re-running.", "Verify outputs/incidents/evidence.json remains intact."),
        ]
    elif profile == "INVALID_DATA":
        steps = [
            _step(1, "Inspect rejected/invalid payload records", "Review order_stream_rejections or error logs to isolate negative quantities, null IDs, or unsupported currencies.", "HIGH", "validate", cited_ids),
            _step(2, "Correct upstream data producer validation", "Tighten input sanitization at the source producer so malformed records are corrected before ingestion.", "HIGH", "ingest", cited_ids),
            _step(3, "Reprocess corrected records", "Re-submit only corrected records through validation after confirming zero schema/value violations.", "MEDIUM", "validate", cited_ids),
        ]
        risks = [
            _risk("DATA_INTEGRITY", "Bypassing validation rules risks storing corrupt quantities or invalid currencies.", "Corrupted revenue totals in processed_orders.", uncertainty_note, cited_ids),
            _risk("OPERATIONAL_DISRUPTION", "Bulk replay of mixed valid/invalid batches may trigger duplicate order rejections.", "Temporary spike in validation rejection rate.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-DQ-01", "Confirm validation rejection rate drops below baseline threshold.", "Inspect order_stream_rejections and pipeline_metrics."),
            _check("VAL-DQ-02", "Verify newly stored orders have valid positive quantities and supported currencies.", "Query processed_orders for anomalous values."),
        ]
        rollback = [
            _rollback(1, "Disable replay batch and restore previous producer validation rules.", "Confirm rejected records are isolated without entering processed_orders."),
            _rollback(2, "Preserve original rejection records for audit.", "Verify rejection logs remain available."),
        ]
    elif profile == "API_TIMEOUT":
        steps = [
            _step(1, "Inspect external API health and timeout logs", "Verify upstream Tax/External API endpoint latency, HTTP 502/503/504 responses, and timeout thresholds.", "CRITICAL", primary_stage, cited_ids),
            _step(2, "Verify circuit-breaker and retry backoff settings", "Review retry/timeout configuration to prevent cascading worker blocking during upstream degradation.", "HIGH", primary_stage, cited_ids),
            _step(3, "Revalidate dependent pipeline stages", "Once external API latency stabilizes, verify downstream calculation and storage stages recover.", "MEDIUM", "store", cited_ids),
        ]
        risks = [
            _risk("DOWNSTREAM_PIPELINE", "Aggressive retries during an upstream outage can amplify load and worsen timeouts.", "Increased latency and worker starvation.", uncertainty_note, cited_ids),
            _risk("OPERATIONAL_DISRUPTION", "Increasing timeout limits too high may stall real-time stream throughput.", "Queue backlog buildup.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-API-01", "Verify external API returns HTTP 200 within normal latency SLA.", "Check pipeline logs for absence of 504/timeout errors."),
            _check("VAL-API-02", "Confirm end-to-end order and revenue processing throughput recovers to baseline.", "Compare current throughput against data/metrics/baseline.json."),
        ]
        rollback = [
            _rollback(1, "Restore previous API timeout and retry configuration.", "Verify configuration matches pre-incident baseline."),
            _rollback(2, "Preserve incident trace and timeout logs.", "Confirm outputs/traces/ preserves the incident timeline."),
        ]
    elif profile == "DB_OR_INFRA":
        steps = [
            _step(1, "Inspect database connectivity and lock state", "Check SQLite/database connection health, file permissions, and concurrent write lock contention.", "CRITICAL", "store", cited_ids),
            _step(2, "Verify storage capacity and connection pool config", "Ensure database path is reachable, disk space is sufficient, and connection timeouts are properly configured.", "HIGH", "store", cited_ids),
            _step(3, "Verify downstream storage persistence", "Confirm newly processed orders and revenue records persist cleanly after connectivity is restored.", "HIGH", "store", cited_ids),
        ]
        risks = [
            _risk("DATA_INTEGRITY", "Restarting storage writers mid-batch without transaction checks may cause partial writes.", "Duplicate or missing stored order records.", uncertainty_note, cited_ids),
            _risk("OPERATIONAL_DISRUPTION", "Forced lock release while another process writes can corrupt SQLite state.", "Database corruption or downtime.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-DB-01", "Verify database connection succeeds with 0 storage errors.", "Check store stage logs and database_latency_ms."),
            _check("VAL-DB-02", "Confirm processed_orders / logistics.db row counts increase normally.", "Run read-only count check against target database."),
        ]
        rollback = [
            _rollback(1, "Restore previous database connection/pool configuration.", "Verify database connectivity in read-only mode."),
            _rollback(2, "Preserve pre-recovery database snapshot and incident evidence.", "Confirm backup integrity before resuming writes."),
        ]
    elif profile == "REVENUE_FAILURE":
        steps = [
            _step(1, "Inspect revenue calculation inputs and logs", "Check calculate_revenue stage inputs (quantity, unit_price, tax_rate, currency) for missing or invalid values.", "CRITICAL", "calculate_revenue", cited_ids),
            _step(2, "Verify revenue calculation and tax rules", "Confirm subtotal, tax_amount, and total_amount formulas match expected business logic.", "HIGH", "calculate_revenue", cited_ids),
            _step(3, "Validate affected revenue records before storage", "Reconcile calculated vs stored revenue records so no unvalidated totals are persisted.", "HIGH", "store", cited_ids),
        ]
        risks = [
            _risk("DATA_INTEGRITY", "Recomputing revenue with stale tax rates or unverified currency conversions introduces financial discrepancy.", "Inaccurate financial reporting.", uncertainty_note, cited_ids),
            _risk("INSUFFICIENT_EVIDENCE", "Processing disruption does not automatically quantify exact monetary loss.", "Overstating or understating financial impact.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-REV-01", "Verify revenue calculation succeeds with 0 failed_orders in calculate_revenue.", "Inspect pipeline_metrics for calculate_revenue stage."),
            _check("VAL-REV-02", "Reconcile stored total_amount against quantity * unit_price + tax_amount.", "Sample recent processed_orders rows."),
        ]
        rollback = [
            _rollback(1, "Revert any tax/currency or calculation logic changes to previous release.", "Verify calculation outputs match historical baseline."),
            _rollback(2, "Preserve affected order/revenue records for financial audit.", "Confirm original incident evidence is untouched."),
        ]
    elif profile in ("LOGISTICS_HUB", "LOGISTICS_VEHICLE", "LOGISTICS_ROUTE", "LOGISTICS_GENERAL"):
        hubs = ", ".join(impact_data.get("affected_hubs") or []) or "affected hub(s)"
        steps = [
            _step(1, f"Inspect capacity and queue depth at {hubs}", "Review hub sorting capacity, active shipment backlog, and exception events in logistics.db.", "CRITICAL", primary_stage, cited_ids),
            _step(2, "Review vehicle availability and route delays", "Inspect vehicle status (active/maintenance/breakdown) and corridor delay metrics for affected routes.", "HIGH", "route_dispatch", cited_ids),
            _step(3, "Assess alternate corridor rerouting or capacity rebalancing", "Evaluate human-approved rerouting or backup vehicle allocation using what-if impact projections.", "MEDIUM", "logistics_network", cited_ids),
        ]
        risks = [
            _risk("OPERATIONAL_DISRUPTION", "Rerouting shipments without checking destination hub capacity can shift congestion downstream.", "Secondary hub bottlenecks and SLA breaches.", uncertainty_note, cited_ids),
            _risk("DOWNSTREAM_PIPELINE", "Reassigning vehicles mid-transit without operator verification may create tracking gaps.", "Inconsistent shipment_events sequence.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-LOG-01", "Verify affected hub throughput and sorting queue return to normal range.", "Inspect hub metrics and shipment_events."),
            _check("VAL-LOG-02", "Confirm delayed/at-risk shipment count stabilizes or decreases.", "Check /api/dashboard/overview at_risk and delayed KPIs."),
        ]
        rollback = [
            _rollback(1, "Restore previous hub routing and vehicle assignment configuration.", "Confirm route hops match baseline configuration."),
            _rollback(2, "Preserve original shipment event history and incident evidence.", "Verify logistics.db audit trail remains intact."),
        ]
    elif profile == "PIPELINE_LATENCY":
        steps = [
            _step(1, "Profile slow pipeline stage latency", f"Inspect processing_latency_ms in {primary_stage} and identify bottlenecks or artificial delays.", "HIGH", primary_stage, cited_ids),
            _step(2, "Review upstream batch size and downstream DB latency", "Check whether high event rate or DB write latency is causing backpressure.", "MEDIUM", primary_stage, cited_ids),
        ]
        risks = [
            _risk("OPERATIONAL_DISRUPTION", "Increasing concurrency without checking DB lock contention may trigger storage failures.", "Transition from latency degradation to hard failures.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-PERF-01", "Confirm processing_latency_ms returns within baseline mean + threshold.", "Compare live metrics against data/metrics/baseline.json."),
        ]
        rollback = [
            _rollback(1, "Restore previous concurrency/rate-limit configuration.", "Verify latency and throughput stabilize."),
        ]
    else:
        # INSUFFICIENT_EVIDENCE or generic fallback
        steps = [
            _step(1, "Collect missing diagnostic evidence before acting", "Gather direct error logs, stage metrics, and recent change records for the affected component.", "HIGH", primary_stage, cited_ids),
            _step(2, "Keep systems in read-only observation mode", "Do not apply configuration or code changes until root cause is supported by retrieved evidence.", "MEDIUM", primary_stage, cited_ids),
        ]
        risks = [
            _risk("INSUFFICIENT_EVIDENCE", "Acting without confirmed root-cause evidence risks misdiagnosing the failure.", "Unintended side effects or masked symptoms.", uncertainty_note, cited_ids),
        ]
        validation = [
            _check("VAL-DIAG-01", "Confirm sufficient retrieved evidence exists to support a root-cause claim.", "Re-run InvestigationAgent after collecting missing logs/metrics."),
        ]
        rollback = [
            _rollback(1, "No changes should be applied under insufficient evidence; preserve current system state.", "Verify read-only posture was maintained."),
        ]

    return {
        "remediation": {
            "incident_id": incident_id,
            "generated_at": utc_now_iso(),
            "root_cause": root_cause_claim,
            "fault_profile": profile,
            "proposed_steps": steps,
            "risks": risks,
            "impact": impact_data,
            "validation": validation,
            "rollback": rollback,
            "confidence": resolved_confidence,
            "execution_mode": "ADVISORY_ONLY",
            "requires_human_action": True,
            "evidence_ids": cited_ids,
            "limitations": list(dict.fromkeys(limitations)),
        }
    }
