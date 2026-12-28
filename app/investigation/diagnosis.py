
"""Final diagnosis assembly with evidence-based hypothesis evaluation."""

from __future__ import annotations

import re
from typing import Any

import config
from app.verification.confidence import calculate_confidence_with_explanation

_CONTEXT_ONLY_SOURCES = frozenset({"incidents", "dependencies"})

_MISSING_INFO_BY_DOMAIN: dict[str, list[str]] = {
    "SCHEMA": [
        "Upstream serializer schema contract and recent diff",
        "Required field definitions for the failing transformation stage",
    ],
    "DATA_QUALITY": [
        "Sample malformed payload records from the upstream source",
        "Input validation rules and recent schema/contract updates",
    ],
    "INFRASTRUCTURE": [
        "Hub/host capacity, queue depth, and resource utilization metrics",
        "Service/vehicle status logs covering the incident window",
    ],
    "SQL": [
        "Database error logs, lock contention metrics, and connection pool state",
        "Recent database configuration or migration changes",
    ],
    "API": [
        "External/upstream API latency, status codes, and retry telemetry",
        "Recent HTTP timeout or rate-limit configuration changes",
    ],
    "APPLICATION": [
        "Application stack trace and recent deployment details",
        "Service configuration diff prior to incident onset",
    ],
}


# Direct root-cause patterns. These are deliberately more specific
# than general downstream symptoms such as zero processed orders.
DOMAIN_PATTERNS = {
    "SCHEMA": (
        r"column .+ not found|missing (?:required )?(?:[a-z0-9_]+ )?(?:column|field)|"
        r"schema mismatch|incompatible type|upstream serializer dropped"
    ),
    "DATA_QUALITY": (
        r"validation failed|invalid (input|quantity|unit_price|order_id)|"
        r"unsupported currency|malformed payload"
    ),
    "INFRASTRUCTURE": (
        r"connection refused|database connection|"
        r"service unavailable|resource exhaustion"
    ),
    "API": r"api timeout|http 50[234]|external service timeout",
    "SQL": r"sql error|database locked|database connection failed",
    "APPLICATION": r"internal error|internal failure",
}

DOWNSTREAM_PATTERNS = (
    r"calculated revenue for 0 orders",
    r"stored 0 processed orders",
)


def _evidence_text(item: dict[str, Any]) -> str:
    """Combine readable evidence fields into searchable text."""
    record = item.get("record", {})
    if not isinstance(record, dict):
        record = {}

    parts = [
        item.get("observation", ""),
        item.get("relevance", ""),
        record.get("message", ""),
        record.get("description", ""),
        record.get("error_details", ""),
        record.get("summary", ""),
        record.get("resolution_note", ""),
        record.get("fault_type", ""),
    ]
    return " ".join(str(part) for part in parts if part).lower()


def evaluate_hypotheses(
    signal: dict[str, Any],
    evidence: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Evaluate hypotheses against actual retrieved evidence."""

    evaluated = []

    for hypothesis in hypotheses:
        domain = str(hypothesis.get("failure_domain", "UNKNOWN")).upper()
        pattern = DOMAIN_PATTERNS.get(domain)

        supporting: list[str] = []
        contradicting: list[str] = []

        for item in evidence:
            if not isinstance(item, dict) or item.get("retrieved") is not True:
                continue

            ev_id = item.get("evidence_id")
            if not isinstance(ev_id, str):
                continue

            text = _evidence_text(item)
            source = str(item.get("source_type", "") or "").lower()

            # Past incidents and dependency maps provide historical/topology context,
            # not standalone direct proof of the current incident's root cause.
            if source in _CONTEXT_ONLY_SOURCES:
                continue

            # Only direct matching observations support a hypothesis.
            if pattern and re.search(pattern, text):
                supporting.append(ev_id)

            # Downstream symptoms are not direct proof of infrastructure,
            # SQL, or API root causes.
            if (
                domain in ("INFRASTRUCTURE", "SQL", "API")
                and any(re.search(p, text) for p in DOWNSTREAM_PATTERNS)
            ):
                continue

            # Successful processing can contradict a failure hypothesis.
            if source == "logs" and re.search(
                r"validated [1-9][0-9]* orders successfully|"
                r"transformed [1-9][0-9]* orders successfully",
                text,
            ):
                if domain in ("SCHEMA", "DATA_QUALITY"):
                    contradicting.append(ev_id)

        supporting = list(dict.fromkeys(supporting))
        contradicting = list(dict.fromkeys(contradicting))

        if contradicting:
            status = "WEAKENED"
            explanation = "Retrieved evidence contradicts this hypothesis."
        elif supporting:
            status = "SUPPORTED"
            explanation = "Direct retrieved evidence matches this failure domain."
        else:
            status = "INCONCLUSIVE"
            explanation = "No direct retrieved evidence supports this hypothesis."

        evaluated.append({
            **hypothesis,
            "supporting_evidence": supporting,
            "supporting_evidence_ids": supporting,
            "contradicting_evidence": contradicting,
            "contradicting_evidence_ids": contradicting,
            "status": status,
            "evaluation_explanation": explanation,
        })

    return evaluated


def build_diagnosis(
    signal: dict[str, Any],
    evidence: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    investigation_mode: str = "DETERMINISTIC_EVIDENCE_FALLBACK",
    preferred_hypothesis_id: str | None = None,
) -> dict[str, Any]:
    """Assemble diagnosis JSON matching the Person 2 -> Person 3 contract."""

    evaluated = evaluate_hypotheses(signal, evidence, hypotheses)

    supported = [
        hypothesis for hypothesis in evaluated
        if hypothesis.get("status") == "SUPPORTED"
    ]

    # Prefer the LLM selection only when it is among directly supported
    # hypotheses. Otherwise use the strongest direct evidence match.
    if preferred_hypothesis_id:
        preferred = [
            hypothesis for hypothesis in supported
            if hypothesis.get("hypothesis_id") == preferred_hypothesis_id
        ]
    else:
        preferred = []

    candidates = preferred or supported

    if candidates:
        top = max(
            candidates,
            key=lambda hypothesis: (
                len(hypothesis.get("supporting_evidence", [])),
                hypothesis.get("failure_domain") == "SCHEMA",
            ),
        )
        cited_ids = top.get("supporting_evidence", [])
        root_status = "PROVISIONAL"
        root_claim = top.get("description", top.get("claim", ""))
        failure_domain = top.get("failure_domain", "UNKNOWN")
    else:
        top = None
        cited_ids = []
        root_status = "UNKNOWN"
        root_claim = "Insufficient direct evidence to determine root cause."
        failure_domain = "UNKNOWN"

    severity = signal.get("severity_hint", "MEDIUM")
    if severity not in config.ALLOWED_SEVERITIES:
        severity = "MEDIUM"

    preliminary = {
        "incident_id": signal.get("incident_id", "INC-UNKNOWN"),
        "investigation_mode": investigation_mode,
        "classification": {
            "failure_domain": (
                failure_domain
                if failure_domain in config.ALLOWED_FAILURE_DOMAINS
                else "UNKNOWN"
            ),
            "severity": severity,
            "is_incident": True,
        },
        "hypotheses": evaluated,
        "timeline": timeline,
        "root_cause": {
            "claim": root_claim,
            "evidence_ids": cited_ids,
            "confidence": 0,
            "status": root_status,
        },
        "missing_information": (
            _MISSING_INFO_BY_DOMAIN.get(
                failure_domain,
                ["Additional direct logs, metrics, and recent change details"],
            )
            if root_status != "UNKNOWN"
            else ["Direct supporting log and metric evidence"]
        ),
    }

    confidence_details = calculate_confidence_with_explanation(preliminary, evidence)
    preliminary["root_cause"]["confidence"] = confidence_details["confidence"]
    preliminary["root_cause"]["confidence_explanation"] = confidence_details["explanation"]

    return preliminary
