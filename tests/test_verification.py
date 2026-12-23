"""Tests for Person 3 security masking, evidence ID validation, and claim validation."""

from __future__ import annotations

from app.security.masking import mask_record, mask_sensitive_text
from app.verification.claim_validator import validate_diagnosis_claims
from app.verification.evidence_store import EvidenceStore


def test_security_masking() -> None:
    raw = "Auth failed for user alice@example.com with api_key=sk-1234567890abcdef and Bearer mySecretToken123"
    masked = mask_sensitive_text(raw)
    assert "alice@example.com" not in masked
    assert "sk-1234567890abcdef" not in masked
    assert "mySecretToken123" not in masked
    assert "[REDACTED_EMAIL]" in masked
    assert "[REDACTED]" in masked

    nested = mask_record({"message": raw, "items": ["password=supersecretpass"]})
    assert "supersecretpass" not in nested["items"][0]


def test_evidence_id_validation_and_claim_rejection() -> None:
    store = EvidenceStore(
        [
            {
                "evidence_id": "EV001",
                "incident_id": "INC-2026-001",
                "source_type": "logs",
                "source_record_id": "LOG002",
                "timestamp": "2026-12-23T10:01:00Z",
                "observation": "Column customer_region not found",
                "relevance": "Supports schema mismatch",
                "retrieved": True,
            }
        ]
    )
    ok, missing = store.validate_ids(["EV001"])
    assert ok is True
    assert missing == []

    bad_ok, bad_missing = store.validate_ids(["EV001", "EV999"])
    assert bad_ok is False
    assert bad_missing == ["EV999"]

    valid_diagnosis = {
        "incident_id": "INC-2026-001",
        "classification": {"failure_domain": "SCHEMA", "severity": "HIGH", "is_incident": True},
        "hypotheses": [
            {
                "hypothesis_id": "H001",
                "description": "Missing column",
                "supporting_evidence": ["EV001"],
                "contradicting_evidence": [],
                "status": "SUPPORTED",
            }
        ],
        "root_cause": {"claim": "Schema mismatch", "evidence_ids": ["EV001"], "confidence": 75, "status": "PROVISIONAL"},
    }
    assert validate_diagnosis_claims(valid_diagnosis, store).is_valid is True

    unsupported_diagnosis = {
        "incident_id": "INC-2026-001",
        "classification": {"failure_domain": "SCHEMA", "severity": "HIGH", "is_incident": True},
        "hypotheses": [],
        "root_cause": {"claim": "Guess without evidence", "evidence_ids": [], "confidence": 80, "status": "CONFIRMED"},
    }
    res = validate_diagnosis_claims(unsupported_diagnosis, store)
    assert res.is_valid is False
    assert any("Unsupported root-cause claim" in err for err in res.errors)
