"""PERSON 3 MODULE: Evidence-weighted confidence scoring."""

from __future__ import annotations

from typing import Any


def calculate_confidence(diagnosis: dict[str, Any], evidence: list[dict[str, Any]]) -> int:
    """Compute evidence-weighted confidence score (0-100) without overclaiming."""
    root_cause = diagnosis.get("root_cause", {})
    cited_ids = set(root_cause.get("evidence_ids", []))
    if not cited_ids:
        return 0

    retrieved_map = {e["evidence_id"]: e for e in evidence if e.get("retrieved")}
    valid_cited = [retrieved_map[eid] for eid in cited_ids if eid in retrieved_map]
    if not valid_cited:
        return 0

    distinct_sources = {e["source_type"] for e in valid_cited}
    score = 35 + min(30, len(valid_cited) * 8) + min(25, len(distinct_sources) * 12)

    # Penalize if contradicting evidence exists on the top hypothesis
    contradicting_count = sum(
        len(h.get("contradicting_evidence", []))
        for h in diagnosis.get("hypotheses", [])
        if h.get("status") == "SUPPORTED"
    )
    score -= contradicting_count * 15
    return max(10, min(92, score))
