"""Final diagnosis assembly."""

from __future__ import annotations

import re
from typing import Any

import config
from app.verification.confidence import calculate_confidence


def evaluate_hypotheses(
    signal: dict[str, Any], evidence: list[dict[str, Any]], hypotheses: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    patterns = {
        "SCHEMA": r"column .+ not found|missing (required )?(column|field)|schema mismatch|incompatible type",
        "DATA_QUALITY": r"validation failed|invalid (input|quantity|unit_price|order_id)|unsupported currency",
        "INFRASTRUCTURE": r"connection refused|database connection|timed out|timeout|service unavailable|http 50[234]",
        "APPLICATION": r"completed slowly|processing latency|internal (error|failure)|resource exhaustion",
    }
    evaluated = []
    for hypothesis in hypotheses:
        domain = hypothesis.get("failure_domain", "UNKNOWN")
        supporting: list[str] = list(hypothesis.get("supporting_evidence", []))
        contradicting: list[str] = list(hypothesis.get("contradicting_evidence", []))
        actual_domain = domain
        pattern = patterns.get(domain)
        if pattern:
            for item in evidence:
                if item.get("retrieved") is not True:
                    continue
                record = item.get("record", {})
                source = item.get("source_type")
                text = str(record.get("message", item.get("observation", ""))).lower()
                ev_id = item["evidence_id"]
                if source == "logs":
                    level = str(record.get("level", "")).upper()
                    if level in ("ERROR", "CRITICAL", "WARN", "WARNING") and re.search(pattern, text):
                        supporting.append(ev_id)
                        if domain == "INFRASTRUCTURE" and re.search(r"api|http", text):
                            actual_domain = "API"
                        elif domain == "INFRASTRUCTURE" and "database" in text:
                            actual_domain = "SQL"
                    if level == "INFO" and (
                        (domain == "DATA_QUALITY" and re.search(r"validated [1-9][0-9]* orders successfully", text))
                        or (domain == "SCHEMA" and re.search(r"transformed [1-9][0-9]* orders", text))
                        or (domain == "INFRASTRUCTURE" and re.search(r"\b(?:database|dependency|api)\b.*\b(?:connected successfully|request succeeded|healthy|available)\b", text))
                    ):
                        contradicting.append(ev_id)
                elif source == "metrics":
                    stage = record.get("stage")
                    rows = record.get("rows_processed")
                    error_rate = record.get("error_rate")
                    if isinstance(rows, (int, float)) and rows > 0 and error_rate == 0:
                        if (domain == "DATA_QUALITY" and stage == "validate") or (
                            domain == "SCHEMA" and stage == "transform"
                        ):
                            contradicting.append(ev_id)
                    if domain != "APPLICATION":
                        continue
                    for observation in signal.get("observations", []):
                        metric = observation.get("metric", "")
                        stage, _, name = metric.rpartition(".")
                        if name == "duration_seconds" and record.get("stage") == (stage or signal.get("stage")):
                            expected = observation.get("expected_value")
                            duration = record.get("duration_seconds")
                            if isinstance(expected, (int, float)) and isinstance(duration, (int, float)):
                                if duration > expected * 2 and duration > expected:
                                    supporting.append(ev_id)
                                elif duration <= expected:
                                    contradicting.append(ev_id)
        supporting = list(dict.fromkeys(supporting))
        contradicting = list(dict.fromkeys(contradicting))
        status = hypothesis.get("status", "INCONCLUSIVE")
        if contradicting:
            status = "WEAKENED"
            explanation = "Retrieved evidence challenges this hypothesis."
        elif supporting and status == "SUPPORTED":
            explanation = "Retrieved evidence directly supports this hypothesis."
        elif supporting:
            status = "SUPPORTED"
            explanation = "Retrieved evidence directly supports this hypothesis."
        else:
            status = "INCONCLUSIVE"
            explanation = "No retrieved evidence directly supports or contradicts this hypothesis."
        evaluated.append({
            **hypothesis,
            "failure_domain": actual_domain,
            "supporting_evidence_ids": supporting,
            "contradicting_evidence_ids": contradicting,
            "supporting_evidence": supporting,
            "contradicting_evidence": contradicting,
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
    supported = [h for h in hypotheses if h.get("status") == "SUPPORTED"]
    if preferred_hypothesis_id:
        supported.sort(
            key=lambda h: (h.get("hypothesis_id") == preferred_hypothesis_id, len(h.get("supporting_evidence", []))),
            reverse=True,
        )
    top = supported[0] if supported else hypotheses[0]
    cited_ids = list(dict.fromkeys(top.get("supporting_evidence", top.get("supporting_evidence_ids", []))))
    severity = signal.get("severity_hint", "MEDIUM")

    preliminary = {
        "incident_id": signal.get("incident_id", "INC-UNKNOWN"),
        "investigation_mode": investigation_mode,
        "classification": {
            "failure_domain": top.get("failure_domain", "UNKNOWN") if cited_ids else "UNKNOWN",
            "severity": severity if severity in config.ALLOWED_SEVERITIES else "MEDIUM",
            "is_incident": True,
        },
        "hypotheses": hypotheses,
        "timeline": timeline,
        "root_cause": {
            "claim": top.get("description", top.get("claim", "")) if cited_ids else "Insufficient evidence to determine root cause.",
            "evidence_ids": cited_ids,
            "confidence": 0,
            "status": "PROVISIONAL" if cited_ids else "UNKNOWN",
        },
        "missing_information": (
            ["Real-time carrier GPS telemetry", "Upstream service trace spans"]
            if cited_ids
            else ["Supporting log and metric evidence"]
        ),
    }

    confidence = calculate_confidence(preliminary, evidence)
    preliminary["root_cause"]["confidence"] = confidence
    return preliminary
