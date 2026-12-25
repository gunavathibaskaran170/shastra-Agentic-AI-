"""Tests for Level 2 Impact & Remediation FastAPI endpoints and Frontend integration."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

import config
from app.dashboard.main import app


def test_impact_and_remediation_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    sig_path = tmp_path / "signal.json"
    diag_path = tmp_path / "diagnosis.json"
    ev_path = tmp_path / "evidence.json"

    sig_path.write_text(
        json.dumps({
            "incident_id": "INC-API-TEST",
            "severity_hint": "CRITICAL",
            "anomaly_type": "THROUGHPUT_DROP",
            "pipeline_stage": "transform",
        }),
        encoding="utf-8",
    )
    diag_path.write_text(
        json.dumps({
            "incident_id": "INC-API-TEST",
            "classification": {"failure_domain": "SCHEMA", "severity": "CRITICAL"},
            "root_cause": {"claim": "Missing column customer_region", "status": "PROVISIONAL", "confidence": 85, "evidence_ids": ["EV-1"]},
            "missing_information": [],
        }),
        encoding="utf-8",
    )
    ev_path.write_text(
        json.dumps([
            {"evidence_id": "EV-1", "source_type": "metrics", "retrieved": True, "record": {"stage": "ingest", "rows_processed": 50, "failed_orders": 50}}
        ]),
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "DEFAULT_SIGNAL_PATH", sig_path)
    monkeypatch.setattr(config, "DEFAULT_DIAGNOSIS_PATH", diag_path)
    monkeypatch.setattr(config, "DEFAULT_EVIDENCE_PATH", ev_path)

    client = TestClient(app)

    r_imp = client.get("/api/incidents/INC-API-TEST/impact")
    assert r_imp.status_code == 200
    body = r_imp.json()
    assert body["impact"]["incident_id"] == "INC-API-TEST"
    assert body["impact"]["affected_orders"]["value"] == 50

    r_post = client.post("/api/incidents/INC-API-TEST/analyze-impact")
    assert r_post.status_code == 200
    assert r_post.json()["overview"]["incident_id"] == "INC-API-TEST"

    r_rem = client.get("/api/incidents/INC-API-TEST/remediation")
    assert r_rem.status_code == 200
    rem = r_rem.json()["remediation"]
    assert rem["execution_mode"] == "ADVISORY_ONLY"
    assert rem["requires_human_action"] is True
    assert rem["fault_profile"] == "MISSING_COLUMN"

    # Missing incident -> 404
    r_404 = client.get("/api/incidents/INC-DOES-NOT-EXIST/impact")
    assert r_404.status_code == 404

    # Invalid incident ID -> 400
    r_400 = client.get("/api/incidents/bad$id/impact")
    assert r_400.status_code == 400


def test_frontend_contains_impact_and_remediation_center() -> None:
    html = (config.BASE_DIR / "app" / "dashboard" / "static" / "index.html").read_text(encoding="utf-8")
    js = (config.BASE_DIR / "app" / "dashboard" / "static" / "app.js").read_text(encoding="utf-8")

    assert "IMPACT ANALYSIS &amp; REMEDIATION CENTER" in html
    for btn_id in ("btn-analyze-impact", "btn-gen-remediation", "btn-refresh-analysis", "rem-incident-select"):
        assert btn_id in html
    assert "/analyze-impact" in js
    assert "/remediation" in js
    assert "resetRemediationUI" in js
