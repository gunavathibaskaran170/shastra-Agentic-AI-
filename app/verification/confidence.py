
"""PERSON 3 MODULE: Evidence-weighted confidence scoring and explanation."""

from __future__ import annotations

import re
from typing import Any

# Downstream symptoms or historical/context records do not carry the same
# evidentiary weight as direct runtime root-cause observations.
_DOWNSTREAM_SYMPTOM_RE = re.compile(
    r"calculated revenue for 0 orders|stored 0 processed orders",
    re.IGNORECASE,
)
_CONTEXT_SOURCE_TYPES = frozenset({"incidents", "dependencies"})


def _evidence_text(item: dict[str, Any]) -> str:
    record = item.get("record", {})
    if not isinstance(record, dict):
        record = {}
    parts = [
        item.get("observation", ""),
        item.get("relevance", ""),
        record.get("message", ""),
        record.get("description", ""),
        record.get("error_details", ""),
    ]
    return " ".join(str(part) for part in parts if part)


def _is_direct_evidence(item: dict[str, Any]) -> bool:
    """Return True if item represents direct operational evidence rather than context or downstream symptom."""
    source_type = str(item.get("source_type", "") or "").lower()
    if source_type in _CONTEXT_SOURCE_TYPES:
        return False
    if _DOWNSTREAM_SYMPTOM_RE.search(_evidence_text(item)):
        return False
    return True


def _find_selected_hypothesis(diagnosis: dict[str, Any]) -> dict[str, Any]:
    root_cause = diagnosis.get("root_cause", {})
    selected_claim = root_cause.get("claim")
    if not selected_claim:
        return {}
    return next(
        (
            hypothesis
            for hypothesis in diagnosis.get("hypotheses", [])
            if isinstance(hypothesis, dict)
            and selected_claim in (hypothesis.get("claim"), hypothesis.get("description"))
        ),
        {},
    )


def calculate_confidence_with_explanation(
    diagnosis: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    """Calculate an evidence-weighted confidence score (0-100) with explanation."""
    root_cause = diagnosis.get("root_cause", {})
    status = root_cause.get("status", "UNKNOWN")

    if status == "UNKNOWN":
        return {
            "confidence": 0,
            "supporting_count": 0,
            "direct_supporting_count": 0,
            "indirect_supporting_count": 0,
            "contradicting_count": 0,
            "explanation": (
                "Confidence is 0/100 because the root-cause status is UNKNOWN "
                "(insufficient direct evidence to determine a root cause)."
            ),
        }

    evidence_by_id = {
        item["evidence_id"]: item
        for item in evidence
        if isinstance(item, dict)
        and item.get("retrieved") is True
        and isinstance(item.get("evidence_id"), str)
    }

    supporting_ids = {
        ev_id for ev_id in root_cause.get("evidence_ids", []) if ev_id in evidence_by_id
    }

    selected_hypothesis = _find_selected_hypothesis(diagnosis)
    contradicting_raw = set(selected_hypothesis.get("contradicting_evidence", [])) | set(
        selected_hypothesis.get("contradicting_evidence_ids", [])
    )
    contradicting_ids = {ev_id for ev_id in contradicting_raw if ev_id in evidence_by_id}

    direct_ids = {ev_id for ev_id in supporting_ids if _is_direct_evidence(evidence_by_id[ev_id])}
    indirect_ids = supporting_ids - direct_ids

    supporting_count = len(supporting_ids)
    direct_count = len(direct_ids)
    indirect_count = len(indirect_ids)
    contradicting_count = len(contradicting_ids)

    if supporting_count == 0:
        return {
            "confidence": 0,
            "supporting_count": 0,
            "direct_supporting_count": 0,
            "indirect_supporting_count": 0,
            "contradicting_count": contradicting_count,
            "explanation": (
                "Confidence is 0/100 because no retrieved supporting evidence "
                "records validate the root-cause claim."
            ),
        }

    # Indirect/downstream/context records are capped so correlated symptoms cannot
    # masquerade as multiple independent proofs.
    indirect_bonus = min(10, 5 * indirect_count)

    if direct_count > 0:
        raw_score = 50 + (15 * direct_count) + indirect_bonus - (20 * contradicting_count)
        basis = (
            f"Base 50 + {15 * direct_count} for {direct_count} direct evidence record(s) "
            f"+ {indirect_bonus} capped bonus for {indirect_count} indirect/context record(s) "
            f"- {20 * contradicting_count} for {contradicting_count} contradicting record(s)"
        )
    else:
        raw_score = 20 + indirect_bonus - (20 * contradicting_count)
        basis = (
            f"Indirect-only base 20 + {indirect_bonus} capped bonus for {indirect_count} "
            f"indirect/context record(s) - {20 * contradicting_count} for "
            f"{contradicting_count} contradicting record(s)"
        )

    score = max(0, min(100, raw_score))
    cap_note = ""
    if status == "PROVISIONAL" and score > 85:
        score = 85
        cap_note = " Capped at 85 because status is PROVISIONAL."

    explanation = (
        f"Heuristic confidence score of {score}/100, not a calibrated probability. "
        f"{basis}, bounded between 0 and 100.{cap_note}"
    )

    return {
        "confidence": score,
        "supporting_count": supporting_count,
        "direct_supporting_count": direct_count,
        "indirect_supporting_count": indirect_count,
        "contradicting_count": contradicting_count,
        "explanation": explanation,
    }


def calculate_confidence(
    diagnosis: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> int:
    """Calculate a confidence score between 0 and 100."""
    return int(calculate_confidence_with_explanation(diagnosis, evidence)["confidence"])
