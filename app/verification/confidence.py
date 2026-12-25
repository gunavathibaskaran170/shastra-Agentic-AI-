
"""PERSON 3 MODULE: Evidence-weighted confidence scoring."""

from __future__ import annotations

from typing import Any


def calculate_confidence(
    diagnosis: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> int:
    """Calculate a confidence score between 0 and 100."""

    root_cause = diagnosis.get("root_cause", {})
    status = root_cause.get("status", "UNKNOWN")

    if status == "UNKNOWN":
        return 0

    valid_evidence_ids = {
        item.get("evidence_id")
        for item in evidence
        if isinstance(item, dict)
        and item.get("retrieved") is True
        and isinstance(item.get("evidence_id"), str)
    }

    supporting_ids = set(root_cause.get("evidence_ids", []))
    supporting_count = len(supporting_ids & valid_evidence_ids)

    selected_claim = root_cause.get("claim")
    selected_hypothesis = next(
        (
            hypothesis
            for hypothesis in diagnosis.get("hypotheses", [])
            if hypothesis.get("claim") == selected_claim
        ),
        {},
    )

    contradicting_ids = set(
        selected_hypothesis.get("contradicting_evidence_ids", [])
    )
    contradicting_count = len(
        contradicting_ids & valid_evidence_ids
    )

    if supporting_count == 0:
        return 0

    score = 50 + (15 * supporting_count) - (20 * contradicting_count)

    if status == "PROVISIONAL":
        score = min(score, 85)

    return max(0, min(100, score))
