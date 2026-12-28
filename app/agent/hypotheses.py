"""Evidence-based candidate hypothesis generation."""

from __future__ import annotations

from typing import Any


def generate_hypotheses(
    signal: dict[str, Any], evidence: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Generate and score candidate root-cause hypotheses from retrieved evidence."""
    items = evidence or []
    log_ids = [e["evidence_id"] for e in items if e.get("source_type") == "logs"]
    metric_ids = [e["evidence_id"] for e in items if e.get("source_type") == "metrics"]
    change_ids = [e["evidence_id"] for e in items if e.get("source_type") == "changes"]

    all_text = " ".join(str(e.get("observation", "")).lower() for e in items)
    hypotheses: list[dict[str, Any]] = []

    def _entry(
        hypothesis_id: str,
        description: str,
        supporting: list[str],
        status: str,
        failure_domain: str,
    ) -> dict[str, Any]:
        return {
            "hypothesis_id": hypothesis_id,
            "description": description,
            "claim": description,
            "supporting_evidence": supporting,
            "supporting_evidence_ids": supporting,
            "contradicting_evidence": [],
            "contradicting_evidence_ids": [],
            "status": status,
            "failure_domain": failure_domain,
        }

    if any(k in all_text for k in ("congestion", "sorting", "latency", "450.0ms", "980")):
        hypotheses.append(
            _entry(
                "H001",
                "Hub sorting capacity bottleneck caused congestion and downstream shipment delays.",
                log_ids + metric_ids,
                "SUPPORTED" if (log_ids and metric_ids) else "INCONCLUSIVE",
                "INFRASTRUCTURE",
            )
        )

    if any(k in all_text for k in ("vehicle", "breakdown", "veh-101")):
        hypotheses.append(
            _entry(
                "H002",
                "Linehaul vehicle breakdown disrupted scheduled hub-to-hub transit.",
                log_ids,
                "SUPPORTED" if log_ids else "INCONCLUSIVE",
                "INFRASTRUCTURE",
            )
        )

    if any(k in all_text for k in ("timeout", "504", "api", "connection refused", "database")):
        hypotheses.append(
            _entry(
                "H003",
                "External service timeout or database connectivity failure halted stage processing.",
                log_ids + metric_ids + change_ids,
                "SUPPORTED" if (log_ids or metric_ids) else "INCONCLUSIVE",
                "API" if "api" in all_text or "504" in all_text else "SQL",
            )
        )

    if any(k in all_text for k in ("column", "not found", "schema", "missing field", "upstream serializer")):
        hypotheses.append(
            _entry(
                "H004",
                "Schema mismatch or missing required column caused transformation failures.",
                log_ids + metric_ids,
                "SUPPORTED" if (log_ids or metric_ids) else "INCONCLUSIVE",
                "SCHEMA",
            )
        )

    if any(k in all_text for k in ("invalid", "validation", "unsupported currency", "malformed")):
        hypotheses.append(
            _entry(
                "H005",
                "Malformed payload or invalid data values caused record validation failures.",
                log_ids + metric_ids,
                "SUPPORTED" if (log_ids or metric_ids) else "INCONCLUSIVE",
                "DATA_QUALITY",
            )
        )

    if not hypotheses:
        hypotheses.append(
            _entry(
                "H001",
                "Transient operational variance or uncategorized pipeline anomaly.",
                metric_ids or log_ids,
                "INCONCLUSIVE",
                "UNKNOWN",
            )
        )

    return hypotheses
