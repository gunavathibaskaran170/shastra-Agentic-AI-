"""PERSON 3 MODULE: Structured JSON incident report generator."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.simulator.metrics_generator import utc_now_iso


def generate_json_report(
    diagnosis: dict[str, Any],
    output_path: Path | None = None,
    evidence: list[dict[str, Any]] | None = None,
    impact: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build and persist a structured JSON incident report."""
    incident_id = str(diagnosis.get("incident_id", "INC-UNKNOWN"))
    target_path = output_path or (config.INCIDENTS_OUTPUT_DIR / f"report_{incident_id}.json")
    target_path.parent.mkdir(parents=True, exist_ok=True)

    confirmed_observations = [
        {"evidence_id": e["evidence_id"], "source": e["source_type"], "observation": e["observation"]}
        for e in (evidence or [])
        if e.get("retrieved")
    ]
    likely_explanations = [
        h for h in diagnosis.get("hypotheses", []) if h.get("status") == "SUPPORTED"
    ]
    unverified_hypotheses = [
        h for h in diagnosis.get("hypotheses", []) if h.get("status") != "SUPPORTED"
    ]

    report = {
        "report_id": f"REP-{uuid.uuid4().hex[:8].upper()}",
        "incident_id": incident_id,
        "generated_at": utc_now_iso(),
        "investigation_mode": diagnosis.get("investigation_mode", "DETERMINISTIC_EVIDENCE_FALLBACK"),
        "classification": diagnosis.get("classification", {}),
        "root_cause": diagnosis.get("root_cause", {}),
        "confirmed_observations": confirmed_observations,
        "likely_explanations": likely_explanations,
        "unverified_hypotheses": unverified_hypotheses,
        "timeline": diagnosis.get("timeline", []),
        "impact_analysis": impact or {},
        "recommended_actions": [
            "Review supporting evidence before executing any operational change (human approval required).",
            "Inspect affected hub capacity, vehicle assignment, or upstream API health.",
        ],
        "missing_information": diagnosis.get("missing_information", []),
        "validation": diagnosis.get("validation", {}),
    }

    target_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            inc_exists = conn.execute("SELECT 1 FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if inc_exists:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO investigation_reports
                    (report_id, incident_id, created_at, failure_domain, root_cause_claim, confidence, status, report_json, markdown_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report["report_id"],
                        incident_id,
                        report["generated_at"],
                        report["classification"].get("failure_domain", "UNKNOWN"),
                        report["root_cause"].get("claim", ""),
                        int(report["root_cause"].get("confidence", 0)),
                        report["root_cause"].get("status", "UNKNOWN"),
                        json.dumps(report),
                        f"outputs/incidents/report_{incident_id}.md",
                    ),
                )
                conn.execute("UPDATE incidents SET status = 'DIAGNOSED' WHERE incident_id = ?", (incident_id,))
                conn.commit()

    return report
