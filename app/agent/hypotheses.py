"""PERSON 2 MODULE: Evidence-based candidate hypothesis generation."""

from __future__ import annotations

from typing import Any


def generate_hypotheses(signal: dict[str, Any], evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Generate and score candidate root-cause hypotheses from retrieved evidence."""
    log_ids = [e["evidence_id"] for e in evidence if e["source_type"] == "logs"]
    metric_ids = [e["evidence_id"] for e in evidence if e["source_type"] == "metrics"]
    change_ids = [e["evidence_id"] for e in evidence if e["source_type"] == "changes"]

    all_text = " ".join(e["observation"].lower() for e in evidence)
    hypotheses: list[dict[str, Any]] = []

    if any(k in all_text for k in ("congestion", "sorting", "latency", "450.0ms", "980")):
        hypotheses.append(
            {
                "hypothesis_id": "H001",
                "description": "Hub sorting capacity bottleneck caused congestion and downstream shipment delays.",
                "supporting_evidence": log_ids + metric_ids,
                "contradicting_evidence": [],
                "status": "SUPPORTED" if (log_ids and metric_ids) else "INCONCLUSIVE",
                "failure_domain": "INFRASTRUCTURE",
            }
        )

    if any(k in all_text for k in ("vehicle", "breakdown", "veh-101")):
        hypotheses.append(
            {
                "hypothesis_id": "H002",
                "description": "Linehaul vehicle breakdown disrupted scheduled hub-to-hub transit.",
                "supporting_evidence": log_ids,
                "contradicting_evidence": [],
                "status": "SUPPORTED" if log_ids else "INCONCLUSIVE",
                "failure_domain": "INFRASTRUCTURE",
            }
        )

    if any(k in all_text for k in ("timeout", "504", "api", "connection refused", "database")):
        hypotheses.append(
            {
                "hypothesis_id": "H003",
                "description": "External service timeout or database connectivity failure halted stage processing.",
                "supporting_evidence": log_ids + metric_ids + change_ids,
                "contradicting_evidence": [],
                "status": "SUPPORTED" if (log_ids or metric_ids) else "INCONCLUSIVE",
                "failure_domain": "API" if "api" in all_text or "504" in all_text else "SQL",
            }
        )

    if any(k in all_text for k in ("invalid", "column", "not found", "schema", "validation")):
        hypotheses.append(
            {
                "hypothesis_id": "H004",
                "description": "Malformed payload or schema mismatch caused record validation/transformation failures.",
                "supporting_evidence": log_ids + metric_ids,
                "contradicting_evidence": [],
                "status": "SUPPORTED" if (log_ids or metric_ids) else "INCONCLUSIVE",
                "failure_domain": "DATA_QUALITY",
            }
        )

    if not hypotheses:
        hypotheses.append(
            {
                "hypothesis_id": "H001",
                "description": "Transient operational variance or uncategorized pipeline anomaly.",
                "supporting_evidence": metric_ids or log_ids,
                "contradicting_evidence": [],
                "status": "INCONCLUSIVE",
                "failure_domain": "UNKNOWN",
            }
        )

    return hypotheses
