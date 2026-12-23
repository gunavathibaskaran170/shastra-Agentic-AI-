from __future__ import annotations

import re
from typing import Any

import config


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
        domain = hypothesis["failure_domain"]
        supporting: list[str] = []
        contradicting: list[str] = []
        actual_domain = domain
        for item in evidence:
            if item.get("retrieved") is not True:
                continue
            record = item.get("record", {})
            source = item.get("source_type")
            text = str(record.get("message", item.get("observation", ""))).lower()
            ev_id = item["evidence_id"]
            if source == "logs":
                level = str(record.get("level", "")).upper()
                if level in ("ERROR", "CRITICAL", "WARN", "WARNING") and re.search(patterns[domain], text):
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
                    if (name == "duration_seconds" and record.get("stage") == (stage or signal.get("stage"))):
                        expected = observation.get("expected_value")
                        duration = record.get("duration_seconds")
                        if isinstance(expected, (int, float)) and isinstance(duration, (int, float)):
                            if duration > expected * 2 and duration > expected:
                                supporting.append(ev_id)
                            elif duration <= expected:
                                contradicting.append(ev_id)
        supporting = list(dict.fromkeys(supporting))
        contradicting = list(dict.fromkeys(contradicting))
        if contradicting:
            status = "WEAKENED"
            explanation = "Retrieved evidence challenges this hypothesis."
        elif supporting:
            status = "SUPPORTED"
            explanation = "Retrieved evidence directly supports this hypothesis."
        else:
            status = "INCONCLUSIVE"
            explanation = "No retrieved evidence directly supports or contradicts this hypothesis."
        evaluated.append({**hypothesis, "failure_domain": actual_domain,
                          "supporting_evidence_ids": supporting, "contradicting_evidence_ids": contradicting,
                          "supporting_evidence": supporting, "contradicting_evidence": contradicting,
                          "status": status, "evaluation_explanation": explanation})
    return evaluated


def build_diagnosis(
    signal: dict[str, Any],
    evidence: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    preferred_hypothesis_id: str | None = None,
) -> dict[str, Any]:
    evaluated = evaluate_hypotheses(signal, evidence, hypotheses)
    supported = [item for item in evaluated if item["status"] == "SUPPORTED"]
    supported.sort(key=lambda item: (
        len(item["supporting_evidence_ids"]), item["hypothesis_id"] == preferred_hypothesis_id
    ), reverse=True)
    chosen = supported[0] if supported else None
    tied = len(supported) > 1 and len(supported[0]["supporting_evidence_ids"]) == len(supported[1]["supporting_evidence_ids"])
    missing = [
        f"Retrieved {source} records are missing."
        for source in ("logs", "metrics", "changes", "dependencies", "incidents")
        if not any(item.get("retrieved") is True and item.get("source_type") == source for item in evidence)
    ]
    if chosen:
        support_count = len(chosen["supporting_evidence_ids"])
        confidence = 45 if tied else min(75, 55 + 10 * support_count)
        explanation = (
            f"Heuristic confidence score of {confidence}/100, not a calibrated probability. "
            f"The hypothesis has {support_count} supporting evidence record(s) and zero contradicting records. "
        )
        if tied:
            explanation += "An equally supported alternative limits confidence to 45. "
        else:
            explanation += "The score starts at 55 and adds 10 points per supporting record, capped at 75. "
        explanation += "Independent causal confirmation is missing."
        root = {"claim": chosen["claim"], "evidence_ids": chosen["supporting_evidence_ids"],
                "confidence": confidence,
                "confidence_explanation": explanation,
                "status": "PROVISIONAL"}
        missing.append("Independent causal confirmation from the affected service or data contract.")
        if tied:
            missing.append("Evidence distinguishing equally supported candidate causes.")
    else:
        root = {"claim": "Root cause is unknown.", "evidence_ids": [], "confidence": 0,
                "confidence_explanation": "Heuristic confidence score of 0/100, not a calibrated probability. "
                "No hypothesis has uncontradicted direct support, so a causal claim cannot be selected.", "status": "UNKNOWN"}
        missing.append("Direct failure evidence establishing the cause of the observed anomaly.")
    severity = signal.get("severity_hint", "UNKNOWN")
    return {
        "incident_id": signal.get("incident_id"),
        "classification": {
            "failure_domain": chosen["failure_domain"] if chosen else "UNKNOWN",
            "severity": severity if severity in config.ALLOWED_SEVERITIES else "UNKNOWN",
            "is_incident": bool(signal.get("observations") or chosen),
        },
        "hypotheses": evaluated,
        "timeline": timeline,
        "root_cause": root,
        "missing_information": missing,
    }
