"""PERSON 3 MODULE (Interface + Core Claim Validation): Root-Cause Claim Validator.

Enforces security & verification rules:
- Validate evidence IDs before accepting claims.
- Reject unsupported root-cause claims (claims without valid retrieved evidence).
- Validate enum values for severity, failure_domain, and root_cause status.

TODO (Person 3): Add semantic alignment checks between claim text and evidence observations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import config
from app.verification.evidence_store import EvidenceStore


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a diagnosis against the EvidenceStore."""

    is_valid: bool
    errors: list[str]


def validate_diagnosis_claims(
    diagnosis: dict[str, Any],
    evidence_store: EvidenceStore,
) -> ValidationResult:
    """Verify that root-cause claims and hypotheses reference valid retrieved evidence IDs."""
    errors: list[str] = []

    classification = diagnosis.get("classification", {})
    if classification.get("failure_domain") not in config.ALLOWED_FAILURE_DOMAINS:
        errors.append(f"Invalid failure_domain: {classification.get('failure_domain')}")
    if classification.get("severity") not in config.ALLOWED_SEVERITIES:
        errors.append(f"Invalid severity: {classification.get('severity')}")

    root_cause = diagnosis.get("root_cause", {})
    rc_status = root_cause.get("status")
    if rc_status not in config.ALLOWED_ROOT_CAUSE_STATUSES:
        errors.append(f"Invalid root_cause status: {rc_status}")

    rc_evidence_ids = root_cause.get("evidence_ids", [])
    if rc_status != "UNKNOWN" and not rc_evidence_ids:
        errors.append("Unsupported root-cause claim: non-UNKNOWN root_cause must cite at least one evidence_id")

    all_ok, missing = evidence_store.validate_ids(rc_evidence_ids)
    if not all_ok:
        errors.append(f"Root-cause claim references unknown/unretrieved evidence_ids: {missing}")

    for hyp in diagnosis.get("hypotheses", []):
        hyp_id = hyp.get("hypothesis_id", "unknown")
        if hyp.get("status") not in config.ALLOWED_HYPOTHESIS_STATUSES:
            errors.append(f"Hypothesis {hyp_id} has invalid status: {hyp.get('status')}")
        for field_name in ("supporting_evidence", "contradicting_evidence"):
            ids = hyp.get(field_name, [])
            ok, missing_hyp = evidence_store.validate_ids(ids)
            if not ok:
                errors.append(f"Hypothesis {hyp_id} {field_name} references missing IDs: {missing_hyp}")

    return ValidationResult(is_valid=len(errors) == 0, errors=errors)
