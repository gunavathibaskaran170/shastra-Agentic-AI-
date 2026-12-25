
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

    if not isinstance(diagnosis, dict):
        raise ValueError("Diagnosis must be a dictionary")

    incident_id = diagnosis.get("incident_id")
    if not isinstance(incident_id, str) or not incident_id.strip():
        raise ValueError("Diagnosis must contain a valid incident_id")

    classification = diagnosis.get("classification", {})
    root_cause = diagnosis.get("root_cause", {})

    if not isinstance(classification, dict):
        raise ValueError("Diagnosis classification must be a dictionary")

    if not isinstance(root_cause, dict):
        raise ValueError("Diagnosis root_cause must be a dictionary")

    if evidence is None:
        evidence = []

    target_path = Path(output_path) if output_path else (
        config.INCIDENTS_OUTPUT_DIR / f"report_{incident_id}.json"
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)

    confirmed_observations = [
        {
            "evidence_id": item["evidence_id"],
            "source": item.get("source_type", "UNKNOWN"),
            "observation": item.get("observation", ""),
        }
        for item in evidence
        if isinstance(item, dict)
        and item.get("retrieved") is True
        and isinstance(item.get("evidence_id"), str)
    ]

    hypotheses = diagnosis.get("hypotheses", [])

    report = {
        "report_version": "1.0",
        "report_id": f"REP-{uuid.uuid4().hex[:8].upper()}",
        "incident_id": incident_id,
        "generated_at": utc_now_iso(),
        "investigation_mode": diagnosis.get(
            "investigation_mode",
            "DETERMINISTIC_EVIDENCE_FALLBACK",
        ),
        "classification": classification,
        "root_cause": root_cause,
        "hypotheses": hypotheses,
        "confirmed_observations": confirmed_observations,
        "likely_explanations": [
            h for h in hypotheses if h.get("status") == "SUPPORTED"
        ],
        "unverified_hypotheses": [
            h for h in hypotheses if h.get("status") != "SUPPORTED"
        ],
        "timeline": diagnosis.get("timeline", []),
        "impact_analysis": impact or {},
        "recommended_actions": [
            "Review supporting evidence before executing any operational change (human approval required).",
            "Inspect affected hub capacity, vehicle assignment, or upstream API health.",
        ],
        "missing_information": diagnosis.get("missing_information", []),
        "validation": diagnosis.get("validation", {}),
    }

    target_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    if LOGISTICS_DB_PATH.exists():
        with get_connection(LOGISTICS_DB_PATH) as conn:
            inc_exists = conn.execute(
                "SELECT 1 FROM incidents WHERE incident_id = ?",
                (incident_id,),
            ).fetchone()

            if inc_exists:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO investigation_reports
                    (report_id, incident_id, created_at, failure_domain,
                     root_cause_claim, confidence, status, report_json,
                     markdown_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report["report_id"],
                        incident_id,
                        report["generated_at"],
                        classification.get("failure_domain", "UNKNOWN"),
                        root_cause.get("claim", ""),
                        int(root_cause.get("confidence", 0)),
                        root_cause.get("status", "UNKNOWN"),
                        json.dumps(report),
                        f"outputs/incidents/report_{incident_id}.md",
                    ),
                )

                conn.execute(
                    "UPDATE incidents SET status = 'DIAGNOSED' WHERE incident_id = ?",
                    (incident_id,),
                )
                conn.commit()

    return report
