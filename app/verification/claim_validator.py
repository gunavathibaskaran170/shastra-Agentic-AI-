"""PERSON 3 MODULE (Interface + Core Claim Validation): Root-Cause Claim Validator.

Enforces security & verification rules:
- Validate evidence IDs before accepting claims.
- Reject unsupported root-cause claims (claims without valid retrieved evidence).
- Validate enum values for severity, failure_domain, and root_cause status.
- Enforce semantic alignment between root-cause claims and cited evidence observations.
- Flag contradictory evidence against CONFIRMED root-cause claims.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import config
from app.verification.evidence_store import EvidenceStore

# Evidence patterns expected to support each failure domain.
SEMANTIC_DOMAIN_PATTERNS: dict[str, str] = {
    "SCHEMA": (
        r"column .+ not found|missing (?:required )?(?:[a-z0-9_]+ )?(?:column|field)|"
        r"schema mismatch|incompatible type|upstream serializer|serialization"
    ),
    "DATA_QUALITY": (
        r"validation failed|invalid (?:input|quantity|unit_price|order_id|value|data)|"
        r"unsupported currency|malformed payload"
    ),
    "INFRASTRUCTURE": (
        r"hub congestion|sorting|capacity bottleneck|vehicle breakdown|"
        r"connection refused|service unavailable|resource exhaustion|cpu|memory"
    ),
    "SQL": r"sql error|database locked|database connection|db connection|query failed",
    "API": r"api timeout|http 50[234]|external service timeout|upstream api|gateway timeout",
    "APPLICATION": r"internal error|internal failure|unhandled exception|crash|traceback",
    "AUTH": r"unauthorized|forbidden|authentication failed|invalid token|permission denied|401|403",
    "NETWORK": r"network|dns|socket timeout|connection reset|packet loss|unreachable",
    "CLOUD_SERVICE": r"cloud service|quota exceeded|throttl|service outage|s3|lambda|gcp|azure|aws",
}

# Topic-level alignment checks: if the claim text itself makes a specific assertion,
# at least one cited evidence item must support that topic.
CLAIM_TOPIC_PATTERNS: tuple[tuple[str, str, str], ...] = (
    (
        "hub sorting / congestion",
        r"congestion|sorting capacity|hub .+ bottleneck|capacity bottleneck",
        r"congestion|sorting|capacity|bottleneck|hub[-_\s]|delayed shipment",
    ),
    (
        "vehicle breakdown",
        r"vehicle breakdown|linehaul",
        r"vehicle|breakdown|linehaul|veh-\d+",
    ),
    (
        "schema / missing column",
        r"schema mismatch|missing (?:required )?(?:[a-z0-9_]+ )?(?:column|field)|column .+ not found",
        r"column .+ not found|missing (?:required )?(?:[a-z0-9_]+ )?(?:column|field)|schema|upstream serializer",
    ),
    (
        "API / external timeout",
        r"api timeout|external service timeout|http 50[234]|gateway timeout",
        r"api timeout|timeout|http 50[234]|external service|gateway",
    ),
    (
        "database / SQL failure",
        r"sql error|database locked|database connection|db connectivity",
        r"sql|database|db connection|sqlite|postgres|mysql|locked",
    ),
)

_HYPOTHESIS_EVIDENCE_FIELDS: tuple[str, ...] = (
    "supporting_evidence",
    "supporting_evidence_ids",
    "contradicting_evidence",
    "contradicting_evidence_ids",
)


def _evidence_text(item: dict[str, Any]) -> str:
    """Combine readable fields of an evidence record into searchable lowercase text."""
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
        record.get("failure_domain", ""),
    ]
    return " ".join(str(part) for part in parts if part).lower()


def _check_semantic_alignment(
    claim_text: str,
    failure_domain: str | None,
    cited_items: list[dict[str, Any]],
) -> list[str]:
    """Verify cited evidence semantically supports the claim topic and failure domain."""
    alignment_errors: list[str] = []
    if not cited_items:
        return alignment_errors

    combined_evidence = " | ".join(_evidence_text(item) for item in cited_items)
    claim_lower = claim_text.lower()

    domain_pattern = SEMANTIC_DOMAIN_PATTERNS.get(str(failure_domain or "").upper())
    if domain_pattern and not re.search(domain_pattern, combined_evidence):
        alignment_errors.append(
            f"Semantic misalignment: cited evidence does not support failure_domain '{failure_domain}'"
        )

    for topic_label, claim_pattern, evidence_pattern in CLAIM_TOPIC_PATTERNS:
        if re.search(claim_pattern, claim_lower) and not re.search(evidence_pattern, combined_evidence):
            alignment_errors.append(
                f"Semantic misalignment: claim asserts '{topic_label}' which is not supported by cited evidence"
            )

    return alignment_errors


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a diagnosis against the EvidenceStore."""

    is_valid: bool
    errors: list[str]


def validate_diagnosis_claims(
    diagnosis: dict[str, Any],
    evidence_store: EvidenceStore,
) -> ValidationResult:
    """Verify root-cause claims, evidence IDs, enums, contradictions, and semantic alignment."""
    errors: list[str] = []

    classification = diagnosis.get("classification", {})
    failure_domain = classification.get("failure_domain")
    if failure_domain not in config.ALLOWED_FAILURE_DOMAINS:
        errors.append(f"Invalid failure_domain: {failure_domain}")
    if classification.get("severity") not in config.ALLOWED_SEVERITIES:
        errors.append(f"Invalid severity: {classification.get('severity')}")

    root_cause = diagnosis.get("root_cause", {})
    rc_status = root_cause.get("status")
    rc_claim = str(root_cause.get("claim", "") or "")
    if rc_status not in config.ALLOWED_ROOT_CAUSE_STATUSES:
        errors.append(f"Invalid root_cause status: {rc_status}")

    rc_evidence_ids = root_cause.get("evidence_ids", [])
    if rc_status != "UNKNOWN" and not rc_evidence_ids:
        errors.append("Unsupported root-cause claim: non-UNKNOWN root_cause must cite at least one evidence_id")

    all_ok, missing = evidence_store.validate_ids(rc_evidence_ids)
    if not all_ok:
        errors.append(f"Root-cause claim references unknown/unretrieved evidence_ids: {missing}")

    items_by_id = {
        item["evidence_id"]: item
        for item in evidence_store.all_items()
        if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
    }
    cited_items = [items_by_id[ev_id] for ev_id in rc_evidence_ids if ev_id in items_by_id]

    if rc_status != "UNKNOWN" and cited_items:
        errors.extend(_check_semantic_alignment(rc_claim, failure_domain, cited_items))

    for hyp in diagnosis.get("hypotheses", []):
        hyp_id = hyp.get("hypothesis_id", "unknown")
        if hyp.get("status") not in config.ALLOWED_HYPOTHESIS_STATUSES:
            errors.append(f"Hypothesis {hyp_id} has invalid status: {hyp.get('status')}")
        for field_name in _HYPOTHESIS_EVIDENCE_FIELDS:
            ids = hyp.get(field_name, [])
            ok, missing_hyp = evidence_store.validate_ids(ids)
            if not ok:
                errors.append(f"Hypothesis {hyp_id} {field_name} references missing IDs: {missing_hyp}")

        # Reject CONFIRMED root cause if its matching hypothesis has contradicting evidence.
        if rc_status == "CONFIRMED" and rc_claim:
            hyp_texts = {
                str(hyp.get("claim", "") or ""),
                str(hyp.get("description", "") or ""),
            }
            if rc_claim in hyp_texts:
                contradicting = set(hyp.get("contradicting_evidence", [])) | set(
                    hyp.get("contradicting_evidence_ids", [])
                )
                valid_contradicting = sorted(contradicting & items_by_id.keys())
                if valid_contradicting:
                    errors.append(
                        f"Root-cause claim cannot be CONFIRMED due to contradicting evidence: {valid_contradicting}"
                    )

    return ValidationResult(is_valid=len(errors) == 0, errors=errors)
