"""Comprehensive tests for Person 2 Level 2 Human Approval Workflow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
from app.dashboard.main import app
from app.logistics.database import get_incident_approval, init_logistics_db


def _setup_isolated_env(tmp_path: Path, monkeypatch, incident_id: str = "INC-APP-001") -> tuple[TestClient, Path]:
    db_path = tmp_path / "test_logistics.db"
    init_logistics_db(db_path)

    sig_path = tmp_path / "signal.json"
    diag_path = tmp_path / "diagnosis.json"
    ev_path = tmp_path / "evidence.json"

    sig_path.write_text(
        json.dumps(
            {
                "incident_id": incident_id,
                "severity_hint": "CRITICAL",
                "anomaly_type": "THROUGHPUT_DROP",
                "pipeline_stage": "transform",
            }
        ),
        encoding="utf-8",
    )
    diag_path.write_text(
        json.dumps(
            {
                "incident_id": incident_id,
                "classification": {"failure_domain": "SCHEMA", "severity": "CRITICAL"},
                "root_cause": {
                    "claim": "Missing column customer_region",
                    "status": "PROVISIONAL",
                    "confidence": 75,
                    "evidence_ids": ["EV-1"],
                },
                "missing_information": [],
            }
        ),
        encoding="utf-8",
    )
    ev_path.write_text(
        json.dumps(
            [
                {
                    "evidence_id": "EV-1",
                    "source_type": "metrics",
                    "retrieved": True,
                    "record": {"stage": "transform", "rows_processed": 0, "error_rate": 1.0},
                }
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "DEFAULT_SIGNAL_PATH", sig_path)
    monkeypatch.setattr(config, "DEFAULT_DIAGNOSIS_PATH", diag_path)
    monkeypatch.setattr(config, "DEFAULT_EVIDENCE_PATH", ev_path)
    monkeypatch.setattr(app.state.logistics_sim, "db_path", db_path)

    return TestClient(app), db_path


def test_default_pending_approval_status(tmp_path: Path, monkeypatch) -> None:
    client, _ = _setup_isolated_env(tmp_path, monkeypatch, "INC-APP-DEFAULT")

    res = client.get("/api/incidents/INC-APP-DEFAULT/approval")
    assert res.status_code == 200
    body = res.json()
    assert body["incident_id"] == "INC-APP-DEFAULT"
    assert body["approval_status"] == "PENDING_APPROVAL"
    assert body["reviewer"] is None
    assert body["decision_comment"] is None
    assert body["audit_history"] == []
    assert body["executed"] is False
    assert body["execution_mode"] == "HUMAN_DECISION_ONLY"


def test_approve_reject_send_back_flows_and_persistence(tmp_path: Path, monkeypatch) -> None:
    client, db_path = _setup_isolated_env(tmp_path, monkeypatch, "INC-APP-FLOW")

    # 1. APPROVE
    r_app = client.post(
        "/api/incidents/INC-APP-FLOW/approval",
        json={"action": "APPROVE", "reviewer": "Alice SRE", "comment": "Plan looks safe."},
    )
    assert r_app.status_code == 200
    b_app = r_app.json()
    assert b_app["approval_status"] == "APPROVED"
    assert b_app["reviewer"] == "Alice SRE"
    assert b_app["executed"] is False
    assert b_app["execution_mode"] == "HUMAN_DECISION_ONLY"
    assert len(b_app["audit_history"]) == 1
    assert b_app["audit_history"][0]["previous_status"] == "PENDING_APPROVAL"
    assert b_app["audit_history"][0]["new_status"] == "APPROVED"

    # Duplicate APPROVE should be rejected as invalid transition
    r_dup = client.post(
        "/api/incidents/INC-APP-FLOW/approval",
        json={"action": "APPROVE", "reviewer": "Alice SRE", "comment": "Duplicate approve"},
    )
    assert r_dup.status_code == 400

    # 2. SEND_BACK
    r_sb = client.post(
        "/api/incidents/INC-APP-FLOW/approval",
        json={"action": "SEND_BACK", "reviewer": "Bob Lead", "comment": "Need rollback timing estimate."},
    )
    assert r_sb.status_code == 200
    b_sb = r_sb.json()
    assert b_sb["approval_status"] == "SENT_BACK"
    assert b_sb["executed"] is False
    assert b_sb["execution_mode"] == "HUMAN_DECISION_ONLY"
    assert len(b_sb["audit_history"]) == 2

    # 3. REJECT
    r_rej = client.post(
        "/api/incidents/INC-APP-FLOW/approval",
        json={"action": "REJECT", "reviewer": "Carol VP", "comment": "Wrong remediation window."},
    )
    assert r_rej.status_code == 200
    b_rej = r_rej.json()
    assert b_rej["approval_status"] == "REJECTED"
    assert b_rej["executed"] is False
    assert b_rej["execution_mode"] == "HUMAN_DECISION_ONLY"
    assert len(b_rej["audit_history"]) == 3

    # Verify persistence directly from SQLite (simulating DB reload)
    persisted = get_incident_approval("INC-APP-FLOW", db_path=db_path)
    assert persisted["approval_status"] == "REJECTED"
    assert persisted["reviewer"] == "Carol VP"
    assert len(persisted["audit_history"]) == 3
    assert [e["action"] for e in persisted["audit_history"]] == ["REJECT", "SEND_BACK", "APPROVE"]


@pytest.mark.parametrize("action", ["REJECT", "SEND_BACK"])
def test_missing_comment_rejected_for_reject_and_send_back(tmp_path: Path, monkeypatch, action: str) -> None:
    client, _ = _setup_isolated_env(tmp_path, monkeypatch, "INC-APP-VAL")

    res = client.post(
        "/api/incidents/INC-APP-VAL/approval",
        json={"action": action, "reviewer": "Alice SRE", "comment": "   "},
    )
    assert res.status_code == 400
    assert "comment" in res.json()["detail"].lower()


def test_missing_reviewer_and_invalid_action_rejected(tmp_path: Path, monkeypatch) -> None:
    client, _ = _setup_isolated_env(tmp_path, monkeypatch, "INC-APP-BAD")

    r_no_reviewer = client.post(
        "/api/incidents/INC-APP-BAD/approval",
        json={"action": "APPROVE", "reviewer": "  ", "comment": "ok"},
    )
    assert r_no_reviewer.status_code == 400
    assert "reviewer" in r_no_reviewer.json()["detail"].lower()

    r_bad_action = client.post(
        "/api/incidents/INC-APP-BAD/approval",
        json={"action": "AUTO_EXECUTE", "reviewer": "Alice SRE", "comment": "nope"},
    )
    assert r_bad_action.status_code == 400
    assert "invalid action" in r_bad_action.json()["detail"].lower()


def test_unknown_incident_returns_404(tmp_path: Path, monkeypatch) -> None:
    client, _ = _setup_isolated_env(tmp_path, monkeypatch, "INC-APP-KNOWN")

    assert client.get("/api/incidents/INC-UNKNOWN-999/approval").status_code == 404
    r_post = client.post(
        "/api/incidents/INC-UNKNOWN-999/approval",
        json={"action": "APPROVE", "reviewer": "Alice SRE", "comment": "ok"},
    )
    assert r_post.status_code == 404


def test_frontend_contains_approval_decision_panel() -> None:
    html = (config.BASE_DIR / "app" / "dashboard" / "static" / "index.html").read_text(encoding="utf-8")
    js = (config.BASE_DIR / "app" / "dashboard" / "static" / "app.js").read_text(encoding="utf-8")

    assert "7. Approval Decision Panel" in html
    assert "Recording an approval does NOT execute production changes automatically." in html
    for el_id in (
        "approval-status-badge",
        "approval-reviewer-input",
        "approval-comment-input",
        "btn-approval-approve",
        "btn-approval-reject",
        "btn-approval-sendback",
        "approval-audit-timeline",
    ):
        assert el_id in html
    assert "approval_updated" in js
    assert "/approval" in js
