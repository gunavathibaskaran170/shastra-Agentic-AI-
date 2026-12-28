"""Tests for Person 3 security masking, evidence store, claim validation, confidence, diagnosis, and reporting."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import config
from app.agent.hypotheses import generate_hypotheses
from app.investigation.diagnosis import build_diagnosis
from app.reporting.json_report import generate_json_report
from app.reporting.markdown_report import generate_markdown_report
from app.security.masking import mask_record, mask_sensitive_text
from app.verification.claim_validator import validate_diagnosis_claims
from app.verification.confidence import calculate_confidence, calculate_confidence_with_explanation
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


def test_enhanced_security_masking() -> None:
    text = (
        'Call +1-555-123-4567 or (555) 123-4567 or 9876543210; '
        'payload={"api_key": "supersecret123", "token": "tok998877"}; '
        'password=abc12; Order ORD-00001 at 2026-12-28T10:00:00Z latency=250.03ms'
    )
    masked = mask_sensitive_text(text)
    assert "555-123-4567" not in masked
    assert "9876543210" not in masked
    assert "supersecret123" not in masked
    assert "tok998877" not in masked
    assert "abc12" not in masked
    assert "[REDACTED_PHONE]" in masked
    assert "ORD-00001" in masked
    assert "2026-12-28T10:00:00Z" in masked
    assert "latency=250.03ms" in masked

    rec = mask_record(
        {
            "api_key": "secret-val-xyz",
            "authorization": "Bearer eyJ.abc.def",
            "order_id": "ORD-00001",
            "nested": [{"secret": "topsecret"}],
        }
    )
    assert rec["api_key"] == "[REDACTED]"
    assert rec["authorization"] == "Bearer [REDACTED]"
    assert rec["order_id"] == "ORD-00001"
    assert rec["nested"][0]["secret"] == "[REDACTED]"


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


def test_evidence_store_filtering_and_json_loading(tmp_path: Path) -> None:
    audit_file = tmp_path / "evidence_audit.jsonl"
    store = EvidenceStore(audit_path=audit_file)
    with pytest.raises(ValueError, match="non-empty string"):
        store.add({"retrieved": True})
    with pytest.raises(ValueError, match="retrieved=True"):
        store.add({"evidence_id": "EV_BAD", "retrieved": False})

    # Deduplication by ID and by (source_type, source_record_id, observation)
    store.add({"evidence_id": "EV001", "source_type": "logs", "source_record_id": "L1", "observation": "err", "retrieved": True})
    store.add({"evidence_id": "EV001", "source_type": "logs", "source_record_id": "L1", "observation": "tampered", "retrieved": True})
    store.add({"evidence_id": "EV002", "source_type": "logs", "source_record_id": "L1", "observation": "err", "retrieved": True})
    assert len(store.all_items()) == 1
    assert store.all_items()[0]["observation"] == "err"
    actions = [entry["action"] for entry in store.audit_trail()]
    assert actions == ["ADDED", "DUPLICATE_ID_IGNORED", "DUPLICATE_CONTENT_IGNORED"]
    assert audit_file.exists()
    assert len(audit_file.read_text(encoding="utf-8").strip().splitlines()) == 3

    json_file = tmp_path / "evidence.json"
    items = [
        {"evidence_id": "EV001", "source_type": "logs", "observation": "ok", "retrieved": True}
    ]
    json_file.write_text(json.dumps(items), encoding="utf-8")
    loaded = EvidenceStore.from_json_file(json_file)
    assert loaded.exists("EV001") is True
    assert loaded.exists("EV999") is False
    assert len(loaded.all_items()) == 1


def test_semantic_alignment_enums_ids_and_contradictions() -> None:
    store = EvidenceStore(
        [
            {
                "evidence_id": "EV001",
                "incident_id": "INC-1",
                "source_type": "logs",
                "timestamp": "2026-12-23T10:01:00Z",
                "observation": "Column customer_region not found",
                "relevance": "Schema error",
                "retrieved": True,
            }
        ]
    )

    for domain in ("INFRASTRUCTURE", "SCHEMA", "UNKNOWN"):
        misaligned = {
            "incident_id": "INC-1",
            "classification": {"failure_domain": domain, "severity": "HIGH", "is_incident": True},
            "hypotheses": [],
            "root_cause": {
                "claim": "Hub sorting capacity bottleneck caused congestion.",
                "evidence_ids": ["EV001"],
                "confidence": 70,
                "status": "PROVISIONAL",
            },
        }
        res = validate_diagnosis_claims(misaligned, store)
        assert res.is_valid is False
        assert any("Semantic misalignment" in err for err in res.errors)

    bad_hyp_ids = {
        "incident_id": "INC-1",
        "classification": {"failure_domain": "SCHEMA", "severity": "INVALID_SEV", "is_incident": True},
        "hypotheses": [
            {
                "hypothesis_id": "H1",
                "status": "BAD_STATUS",
                "supporting_evidence": ["EV001"],
                "supporting_evidence_ids": ["EV999"],
                "contradicting_evidence": [],
                "contradicting_evidence_ids": ["EV888"],
            }
        ],
        "root_cause": {
            "claim": "Schema mismatch",
            "evidence_ids": ["EV001"],
            "confidence": 65,
            "status": "PROVISIONAL",
        },
    }
    res_bad = validate_diagnosis_claims(bad_hyp_ids, store)
    assert res_bad.is_valid is False
    assert any("Invalid severity" in err for err in res_bad.errors)
    assert any("BAD_STATUS" in err for err in res_bad.errors)
    assert any("EV999" in err for err in res_bad.errors)
    assert any("EV888" in err for err in res_bad.errors)

    contradicted_confirmed = {
        "incident_id": "INC-1",
        "classification": {"failure_domain": "SCHEMA", "severity": "HIGH", "is_incident": True},
        "hypotheses": [
            {
                "hypothesis_id": "H1",
                "claim": "Schema mismatch",
                "status": "WEAKENED",
                "supporting_evidence": ["EV001"],
                "contradicting_evidence": ["EV001"],
            }
        ],
        "root_cause": {
            "claim": "Schema mismatch",
            "evidence_ids": ["EV001"],
            "confidence": 65,
            "status": "CONFIRMED",
        },
    }
    res_contra = validate_diagnosis_claims(contradicted_confirmed, store)
    assert res_contra.is_valid is False
    assert any("cannot be CONFIRMED" in err for err in res_contra.errors)


def test_confidence_scoring_rules_and_explanation() -> None:
    evidence = [
        {"evidence_id": "EV001", "source_type": "logs", "observation": "Column customer_region not found", "retrieved": True},
        {"evidence_id": "EV002", "source_type": "logs", "observation": "Column order_zone not found", "retrieved": True},
        {"evidence_id": "EV003", "source_type": "logs", "observation": "Column ship_mode not found", "retrieved": True},
        {"evidence_id": "EV004", "source_type": "logs", "observation": "Column hub_code not found", "retrieved": True},
        {"evidence_id": "EV005", "source_type": "incidents", "observation": "Past incident missing field", "retrieved": True},
    ]

    assert calculate_confidence({"root_cause": {"status": "UNKNOWN", "evidence_ids": ["EV001"]}}, evidence) == 0
    assert calculate_confidence({"root_cause": {"status": "PROVISIONAL", "evidence_ids": []}}, evidence) == 0
    assert calculate_confidence({"root_cause": {"status": "PROVISIONAL", "evidence_ids": ["EV001", "EV001", "EV001"]}}, evidence) == 65
    assert calculate_confidence({"root_cause": {"status": "PROVISIONAL", "evidence_ids": ["EV001", "EV005"]}}, evidence) == 70

    # Both contradicting_evidence and contradicting_evidence_ids penalize score equally
    assert calculate_confidence(
        {
            "root_cause": {"claim": "c1", "status": "PROVISIONAL", "evidence_ids": ["EV001"]},
            "hypotheses": [{"claim": "c1", "contradicting_evidence": ["EV002"]}],
        },
        evidence,
    ) == 45
    assert calculate_confidence(
        {
            "root_cause": {"claim": "c1", "status": "PROVISIONAL", "evidence_ids": ["EV001"]},
            "hypotheses": [{"claim": "c1", "contradicting_evidence_ids": ["EV002"]}],
        },
        evidence,
    ) == 45

    # Provisional cap at 85; confirmed bounded at 100
    prov_4 = calculate_confidence_with_explanation(
        {"root_cause": {"status": "PROVISIONAL", "evidence_ids": ["EV001", "EV002", "EV003", "EV004"]}},
        evidence,
    )
    assert prov_4["confidence"] == 85
    assert "Capped at 85" in prov_4["explanation"]
    assert calculate_confidence(
        {"root_cause": {"status": "CONFIRMED", "evidence_ids": ["EV001", "EV002", "EV003", "EV004"]}},
        evidence,
    ) == 100

    # Six downstream-only symptoms must not inflate confidence
    downstream = [
        {"evidence_id": f"D{i}", "source_type": "logs", "observation": "Calculated revenue for 0 orders", "retrieved": True}
        for i in range(1, 7)
    ]
    ds_res = calculate_confidence_with_explanation(
        {"root_cause": {"status": "CONFIRMED", "evidence_ids": [f"D{i}" for i in range(1, 7)]}},
        downstream,
    )
    assert ds_res["confidence"] == 30
    assert ds_res["direct_supporting_count"] == 0
    assert ds_res["indirect_supporting_count"] == 6


def test_special_schema_diagnosis_excludes_downstream_and_past_context_only() -> None:
    special_evidence = [
        {"evidence_id": "EV001", "incident_id": "INC-S", "source_type": "logs", "timestamp": "2026-12-23T10:01:00Z", "observation": "Column customer_region not found", "retrieved": True},
        {"evidence_id": "EV002", "incident_id": "INC-S", "source_type": "logs", "timestamp": "2026-12-23T10:01:05Z", "observation": "100 orders failed during transformation", "retrieved": True},
        {"evidence_id": "EV003", "incident_id": "INC-S", "source_type": "logs", "timestamp": "2026-12-23T10:01:10Z", "observation": "Calculated revenue for 0 orders (total=0.00)", "retrieved": True},
        {"evidence_id": "EV004", "incident_id": "INC-S", "source_type": "logs", "timestamp": "2026-12-23T10:01:15Z", "observation": "Stored 0 processed orders into orders.db", "retrieved": True},
        {"evidence_id": "EV005", "incident_id": "INC-S", "source_type": "changes", "timestamp": "2026-12-23T09:45:00Z", "observation": "Upstream serializer was recently updated", "retrieved": True},
        {"evidence_id": "EV006", "incident_id": "INC-S", "source_type": "incidents", "timestamp": "2026-11-15T14:20:00Z", "observation": "Previous incident involved missing customer_region field", "retrieved": True},
    ]
    hyps = generate_hypotheses({"incident_id": "INC-S"}, special_evidence)
    diag = build_diagnosis({"incident_id": "INC-S", "severity_hint": "HIGH"}, special_evidence, hyps, [])
    assert diag["classification"]["failure_domain"] == "SCHEMA"
    assert diag["root_cause"]["status"] == "PROVISIONAL"
    assert diag["root_cause"]["evidence_ids"] == ["EV001"]
    assert diag["root_cause"]["confidence"] == 65
    assert "confidence_explanation" in diag["root_cause"]
    assert validate_diagnosis_claims(diag, EvidenceStore(special_evidence)).is_valid is True

    # Historical incident alone must not diagnose an unrelated incident as SCHEMA
    past_only = [special_evidence[-1]]
    hyps_past = generate_hypotheses({"incident_id": "INC-PAST"}, past_only)
    diag_past = build_diagnosis({"incident_id": "INC-PAST", "severity_hint": "MEDIUM"}, past_only, hyps_past, [])
    assert diag_past["root_cause"]["status"] == "UNKNOWN"
    assert diag_past["root_cause"]["confidence"] == 0


def test_json_and_markdown_reports_content_and_readability(tmp_path: Path) -> None:
    evidence = [
        {
            "evidence_id": "EV001",
            "source_type": "logs",
            "observation": "Column customer_region not found for user alice@example.com",
            "retrieved": True,
        },
        {
            "evidence_id": "EV011",
            "source_type": "dependencies",
            "observation": json.dumps({"pipeline": "revenue_pipeline", "services": {"ingest": [], "transform": ["ingest"]}}),
            "retrieved": True,
        },
        {
            "evidence_id": "EV012",
            "source_type": "incidents",
            "observation": json.dumps(
                {
                    "incident_id": "INC-2026-000",
                    "failure_domain": "SCHEMA",
                    "summary": "Upstream serializer dropped region field",
                    "resolution_note": "Restored customer_region field",
                }
            ),
            "retrieved": True,
        },
    ]
    diagnosis = {
        "incident_id": "INC-REP-001",
        "investigation_mode": "DETERMINISTIC_EVIDENCE_FALLBACK",
        "classification": {"failure_domain": "SCHEMA", "severity": "HIGH", "is_incident": True},
        "hypotheses": [
            {
                "hypothesis_id": "H004",
                "failure_domain": "SCHEMA",
                "claim": "Schema mismatch caused transformation failures.",
                "status": "SUPPORTED",
                "supporting_evidence": ["EV001"],
                "contradicting_evidence": [],
                "evaluation_explanation": "Direct retrieved evidence matches this failure domain.",
            }
        ],
        "timeline": [
            {
                "timestamp": "2026-12-23T10:01:00Z",
                "event": evidence[1]["observation"],
                "evidence_ids": ["EV011"],
            }
        ],
        "root_cause": {
            "claim": "Schema mismatch caused transformation failures.",
            "status": "PROVISIONAL",
            "confidence": 65,
            "evidence_ids": ["EV001"],
            "confidence_explanation": "Heuristic confidence score of 65/100.",
        },
        "missing_information": ["Upstream serializer schema contract"],
        "validation": {"is_valid": True, "errors": []},
    }

    json_path = tmp_path / "incident_report.json"
    md_path = tmp_path / "incident_report.md"
    report = generate_json_report(diagnosis, output_path=json_path, evidence=evidence, markdown_path=md_path)
    generate_markdown_report(diagnosis, output_path=md_path, report_data=report)

    assert report["report_id"].startswith("REP-")
    assert report["incident_id"] == "INC-REP-001"
    assert any("serializer" in a.lower() for a in report["recommended_actions"])
    assert "alice@example.com" not in json_path.read_text(encoding="utf-8")

    md_text = md_path.read_text(encoding="utf-8")
    assert "Pipeline 'revenue_pipeline' dependency map (2 services:" in md_text
    assert "Past incident INC-2026-000 (SCHEMA):" in md_text
    assert '{"pipeline":' not in md_text
    assert "No readable event details available." not in md_text


def test_llm_usage_tracking_and_level2_report_sections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    from app.agent import llm_client as llm_mod
    from app.agent.orchestrator import InvestigationAgent

    fake_payload = {
        "modelVersion": "gemini-2.5-flash-001",
        "usageMetadata": {
            "promptTokenCount": 120,
            "candidatesTokenCount": 30,
            "totalTokenCount": 150,
        },
        "candidates": [
            {
                "content": {
                    "parts": [{"text": json.dumps({"preferred_hypothesis_id": None})}]
                }
            }
        ],
    }

    class _FakeResp(io.StringIO):
        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-123456")
    monkeypatch.setattr(llm_mod, "urlopen", lambda req, timeout=15: _FakeResp(json.dumps(fake_payload)))

    client = llm_mod.LLMClient(provider="gemini", model="gemini-2.5-flash")
    resp = client.generate("sys", "user")
    assert resp["mode"] == "gemini"
    assert resp["model"] == "gemini-2.5-flash-001"
    assert resp["usage"]["input_tokens"] == 120
    assert resp["usage"]["output_tokens"] == 30
    assert resp["usage"]["total_tokens"] == 150
    assert resp["usage"]["llm_calls"] == 1
    assert resp["usage"]["external_services_used"] == ["gemini:gemini-2.5-flash-001"]

    # Offline fallback tracks tool calls with zero tokens
    agent = InvestigationAgent(llm_client=llm_mod.LLMClient(provider="none"))
    diag = agent.investigate(
        {
            "incident_id": "INC-USAGE-TEST",
            "timestamp": "2026-12-28T10:00:00Z",
            "severity_hint": "HIGH",
            "anomaly_type": "missing_column",
            "description": "Column missing",
        }
    )
    assert diag["usage"]["tool_calls_count"] >= 1
    assert diag["usage"]["total_tokens"] == 0
    trace_path = config.TRACES_OUTPUT_DIR / "INC-USAGE-TEST.json"
    assert trace_path.exists()
    trace_data = json.loads(trace_path.read_text(encoding="utf-8"))
    assert trace_data["tool_calls_count"] == diag["usage"]["tool_calls_count"]
    assert trace_data["usage"]["input_tokens"] == 0
    trace_path.unlink(missing_ok=True)

    # Level 2 report includes impact, remediation, approval, and usage sections
    impact = {"impact": {"category": "ORDER_PIPELINE", "severity": "HIGH", "affected_orders": {"value": 100, "status": "CONFIRMED"}, "revenue_impact": {"value": None, "status": "UNKNOWN", "currency": "USD", "disruption_detected": True}, "limitations": ["No dollar values"]}}
    remediation = {"remediation": {"execution_mode": "ADVISORY_ONLY", "requires_human_action": True, "fault_profile": "MISSING_COLUMN", "proposed_steps": [{"step_number": 1, "priority": "CRITICAL", "title": "Inspect schema", "description": "Check customer_region"}], "risks": [{"category": "DATA_INTEGRITY", "description": "Default fill skew"}], "validation": [{"check_id": "VAL-1", "description": "Check columns"}], "rollback": [{"step": 1, "description": "Revert serializer"}]}}
    approval = {"incident_id": "INC-LVL2-001", "approval_status": "APPROVED", "reviewer": "Alice", "decision_comment": "Looks good", "updated_at": "2026-12-28T10:05:00Z", "executed": False, "execution_mode": "HUMAN_DECISION_ONLY", "audit_history": [{"timestamp": "2026-12-28T10:05:00Z", "action": "APPROVE", "previous_status": "PENDING_APPROVAL", "new_status": "APPROVED", "reviewer": "Alice", "comment": "Looks good"}]}
    diag["incident_id"] = "INC-LVL2-001"
    diag["usage"] = {
        "llm_mode": "gemini",
        "provider": "gemini",
        "model": "gemini-2.5-flash-001",
        "llm_calls": 1,
        "input_tokens": 120,
        "output_tokens": 30,
        "total_tokens": 150,
        "tool_calls_count": 5,
        "tool_calls_by_source": {"logs": 1, "metrics": 1, "changes": 1, "dependencies": 1, "incidents": 1},
        "external_services_used": ["gemini:gemini-2.5-flash-001"],
    }

    jp = tmp_path / "l2.json"
    mp = tmp_path / "l2.md"
    rep = generate_json_report(diag, output_path=jp, evidence=[], impact=impact, markdown_path=mp, remediation=remediation, approval=approval)
    generate_markdown_report(diag, output_path=mp, report_data=rep)

    assert rep["report_version"] == "2.0"
    assert rep["remediation"]["execution_mode"] == "ADVISORY_ONLY"
    assert rep["approval"]["approval_status"] == "APPROVED"
    assert rep["usage"]["total_tokens"] == 150
    md = mp.read_text(encoding="utf-8")
    assert "## 8. Impact Analysis" in md
    assert "## 9. Advisory Remediation Plan" in md
    assert "## 10. Human Approval Status" in md
    assert "## 11. Usage & Observability Summary" in md
    assert "gemini-2.5-flash-001" in md
    assert "120 / 30 / 150" in md
    assert "Alice" in md
    assert "ADVISORY_ONLY" in md
