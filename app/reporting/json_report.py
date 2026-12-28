
"""PERSON 3 MODULE: Structured JSON incident report generator."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import config
from app.logistics.database import LOGISTICS_DB_PATH, get_connection
from app.security.masking import mask_record
from app.simulator.metrics_generator import utc_now_iso

_ACTIONS_BY_DOMAIN: dict[str, list[str]] = {
    "SCHEMA": [
        "Diff the upstream payload serializer against the transformation schema contract.",
        "Restore missing required fields or roll back the offending serializer version.",
    ],
    "DATA_QUALITY": [
        "Quarantine malformed input records and inspect upstream validation rules.",
        "Confirm payload sanitization checks before replaying failed batches.",
    ],
    "INFRASTRUCTURE": [
        "Inspect affected hub capacity, queue depth, and vehicle/resource assignment.",
        "Evaluate load redistribution or scaling options to clear congestion.",
    ],
    "SQL": [
        "Check database connectivity, lock contention, and recent migration changes.",
        "Verify connection pool health before resuming failed write stages.",
    ],
    "API": [
        "Inspect external/upstream API latency, error codes, and timeout thresholds.",
        "Confirm downstream retry/circuit-breaker settings are safe before replaying.",
    ],
}


def _recommended_actions_for_domain(failure_domain: str) -> list[str]:
    base = [
        "Review supporting evidence before executing any operational change (human approval required)."
    ]
    domain_actions = _ACTIONS_BY_DOMAIN.get(
        str(failure_domain or "UNKNOWN").upper(),
        ["Collect additional direct logs and metrics before selecting a remediation action."],
    )
    return base + domain_actions


def generate_json_report(
    diagnosis: dict[str, Any],
    output_path: Path | None = None,
    evidence: list[dict[str, Any]] | None = None,
    impact: dict[str, Any] | None = None,
    markdown_path: Path | None = None,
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
            "observation": mask_record(item.get("observation", "")),
        }
        for item in evidence
        if isinstance(item, dict)
        and item.get("retrieved") is True
        and isinstance(item.get("evidence_id"), str)
    ]

    hypotheses = diagnosis.get("hypotheses", [])
    failure_domain = str(classification.get("failure_domain", "UNKNOWN"))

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
        "recommended_actions": _recommended_actions_for_domain(failure_domain),
        "missing_information": diagnosis.get("missing_information", []),
        "validation": diagnosis.get("validation", {}),
    }

    masked_report = mask_record(report)

    target_path.write_text(
        json.dumps(masked_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    stored_md_path = (
        str(markdown_path)
        if markdown_path is not None
        else f"outputs/incidents/report_{incident_id}.md"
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
                        masked_report["report_id"],
                        incident_id,
                        masked_report["generated_at"],
                        classification.get("failure_domain", "UNKNOWN"),
                        root_cause.get("claim", ""),
                        int(root_cause.get("confidence", 0)),
                        root_cause.get("status", "UNKNOWN"),
                        json.dumps(masked_report),
                        stored_md_path,
                    ),
                )

                conn.execute(
                    "UPDATE incidents SET status = 'DIAGNOSED' WHERE incident_id = ?",
                    (incident_id,),
                )
                conn.commit()

    return masked_report
