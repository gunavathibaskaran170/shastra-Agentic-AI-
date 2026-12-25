"""Tests for the Advisory-Only Remediation Engine (Phases 2 & 6)."""

from __future__ import annotations

from app.remediation.remediation import generate_remediation


def _assert_advisory_invariants(rem: dict) -> None:
    assert rem["execution_mode"] == "ADVISORY_ONLY"
    assert rem["requires_human_action"] is True
    assert len(rem["proposed_steps"]) >= 1
    assert len(rem["risks"]) >= 1
    assert len(rem["validation"]) >= 1
    assert len(rem["rollback"]) >= 1
    assert all(chk["completed"] is False for chk in rem["validation"])
    assert all(rb["manual_only"] is True for rb in rem["rollback"])


def test_missing_column_remediation() -> None:
    signal = {"incident_id": "INC-1", "pipeline_stage": "transform", "anomaly_type": "THROUGHPUT_DROP"}
    diagnosis = {
        "incident_id": "INC-1",
        "classification": {"failure_domain": "SCHEMA", "severity": "CRITICAL"},
        "root_cause": {"claim": "Missing column customer_region", "status": "PROVISIONAL", "evidence_ids": ["EV-1"], "confidence": 85},
    }
    evidence = [{"evidence_id": "EV-1", "retrieved": True}]
    impact = {"impact": {"incident_id": "INC-1", "category": "ORDER_PIPELINE", "affected_stages": ["transform"], "limitations": []}}

    out = generate_remediation(signal, diagnosis, evidence, 85, impact)["remediation"]
    _assert_advisory_invariants(out)
    assert out["fault_profile"] == "MISSING_COLUMN"
    assert any("schema" in s["title"].lower() for s in out["proposed_steps"])


def test_invalid_data_remediation() -> None:
    signal = {"incident_id": "INC-2", "pipeline_stage": "validate", "anomaly_type": "VALIDATION_SPIKE"}
    diagnosis = {
        "incident_id": "INC-2",
        "classification": {"failure_domain": "DATA_QUALITY", "severity": "HIGH"},
        "root_cause": {"claim": "Invalid quantity and currency", "status": "PROVISIONAL", "evidence_ids": ["EV-2"], "confidence": 80},
    }
    out = generate_remediation(signal, diagnosis, [{"evidence_id": "EV-2", "retrieved": True}], 80, {"impact": {"category": "ORDER_PIPELINE"}})["remediation"]
    _assert_advisory_invariants(out)
    assert out["fault_profile"] == "INVALID_DATA"


def test_logistics_remediation() -> None:
    signal = {"incident_id": "INC-3", "pipeline_stage": "sorting", "anomaly_type": "HUB_CONGESTION"}
    diagnosis = {
        "incident_id": "INC-3",
        "classification": {"failure_domain": "INFRASTRUCTURE", "severity": "HIGH"},
        "root_cause": {"claim": "Hub MEM capacity congestion", "status": "PROVISIONAL", "evidence_ids": ["EV-3"], "confidence": 75},
    }
    impact = {"impact": {"category": "LOGISTICS", "affected_hubs": ["MEM"], "affected_stages": ["sorting"]}}
    out = generate_remediation(signal, diagnosis, [{"evidence_id": "EV-3", "retrieved": True}], 75, impact)["remediation"]
    _assert_advisory_invariants(out)
    assert out["fault_profile"] == "LOGISTICS_HUB"
    assert any("MEM" in s["title"] for s in out["proposed_steps"])


def test_insufficient_evidence_remediation() -> None:
    out = generate_remediation(
        {"incident_id": "INC-UNK"},
        {"incident_id": "INC-UNK", "classification": {"failure_domain": "UNKNOWN"}, "root_cause": {"status": "UNKNOWN", "claim": "Insufficient evidence"}},
        [],
        0,
        {"impact": {"category": "ORDER_PIPELINE", "limitations": ["No evidence"]}},
    )["remediation"]
    _assert_advisory_invariants(out)
    assert out["fault_profile"] == "INSUFFICIENT_EVIDENCE"
    assert any("No evidence" in lim for lim in out["limitations"])
