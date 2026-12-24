"""PERSON 2 MODULE: Final diagnosis assembly."""

from __future__ import annotations

from typing import Any

from app.verification.confidence import calculate_confidence


def build_diagnosis(
    signal: dict[str, Any],
    evidence: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    investigation_mode: str = "DETERMINISTIC_EVIDENCE_FALLBACK",
) -> dict[str, Any]:
    """Assemble diagnosis JSON matching the Person 2 -> Person 3 contract."""
    supported = [h for h in hypotheses if h.get("status") == "SUPPORTED"]
    top = supported[0] if supported else hypotheses[0]
    cited_ids = list(dict.fromkeys(top.get("supporting_evidence", [])))

    preliminary = {
        "incident_id": signal.get("incident_id", "INC-UNKNOWN"),
        "investigation_mode": investigation_mode,
        "classification": {
            "failure_domain": top.get("failure_domain", "UNKNOWN") if cited_ids else "UNKNOWN",
            "severity": signal.get("severity_hint", "MEDIUM"),
            "is_incident": True,
        },
        "hypotheses": hypotheses,
        "timeline": timeline,
        "root_cause": {
            "claim": top["description"] if cited_ids else "Insufficient evidence to determine root cause.",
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
