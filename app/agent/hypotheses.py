from __future__ import annotations

from typing import Any


def generate_hypotheses(
    signal: dict[str, Any], evidence: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    stage = signal.get("stage", "affected stage")
    candidates = (
        ("SCHEMA", f"A structural data contract mismatch disrupted {stage}.",
         "Look for missing fields, columns or incompatible types in stage errors."),
        ("DATA_QUALITY", f"Invalid input records caused failures affecting {stage}.",
         "Look for validation failures and rejected records."),
        ("INFRASTRUCTURE", f"An unavailable external dependency disrupted {stage}.",
         "Look for connection failures, request timeouts or service errors."),
        ("APPLICATION", f"Internal processing degradation affected {stage}.",
         "Look for slow execution, elevated duration or internal processing errors."),
    )
    return [
        {"hypothesis_id": f"H{index:03d}", "failure_domain": domain,
         "claim": claim, "test": test, "supporting_evidence_ids": [],
         "contradicting_evidence_ids": [], "status": "INCONCLUSIVE"}
        for index, (domain, claim, test) in enumerate(candidates, 1)
    ]
