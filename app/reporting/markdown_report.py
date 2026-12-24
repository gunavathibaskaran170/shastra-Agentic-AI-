
"""PERSON 3 MODULE: Human-readable Markdown incident report."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config


def format_timeline_event(raw_event: Any) -> list[str]:
    """Convert an event dictionary or JSON string into readable Markdown."""

    if isinstance(raw_event, str):
        try:
            parsed = json.loads(raw_event)
            if isinstance(parsed, dict):
                raw_event = parsed
            else:
                return [f"- **Event:** {raw_event}"]
        except (json.JSONDecodeError, TypeError):
            return [f"- **Event:** {raw_event}"]

    if not isinstance(raw_event, dict):
        return [f"- **Event:** {raw_event}"]

    lines = []

    message = (
        raw_event.get("message")
        or raw_event.get("summary")
        or raw_event.get("description")
        or raw_event.get("resolution_note")
    )

    if message:
        lines.append(f"- **Event:** {message}")

    fields = [
        ("Service", "service"),
        ("Stage", "processing_stage"),
        ("Metric stage", "stage"),
        ("Severity", "log_level"),
        ("Event type", "event_type"),
        ("Change ID", "change_id"),
        ("Author", "author"),
        ("Fault type", "fault_type"),
    ]

    for label, key in fields:
        value = raw_event.get(key)
        if value is not None:
            lines.append(f"- **{label}:** {value}")

    if raw_event.get("error_details"):
        lines.append(f"- **Error details:** {raw_event['error_details']}")

    metric_fields = [
        ("Rows processed", "rows_processed"),
        ("Failed orders", "failed_orders"),
        ("Error rate", "error_rate"),
        ("Processing latency (ms)", "processing_latency_ms"),
    ]

    for label, key in metric_fields:
        value = raw_event.get(key)
        if value is not None:
            lines.append(f"- **{label}:** {value}")

    if not lines:
        lines.append("- **Event:** No readable event details available.")

    return lines


def generate_markdown_report(
    diagnosis: dict[str, Any],
    output_path: Path | None = None,
    report_data: dict[str, Any] | None = None,
) -> Path:
    """Generate a Markdown report for CLI and dashboard workflows."""

    if not isinstance(diagnosis, dict):
        raise ValueError("Diagnosis must be a dictionary")

    incident_id = diagnosis.get("incident_id")
    if not isinstance(incident_id, str) or not incident_id.strip():
        raise ValueError("Diagnosis must contain a valid incident_id")

    classification = diagnosis.get("classification", {})
    root_cause = diagnosis.get("root_cause", {})

    if not isinstance(classification, dict):
        raise ValueError("Classification must be a dictionary")

    if not isinstance(root_cause, dict):
        raise ValueError("Root cause must be a dictionary")

    if report_data is None:
        report_data = {}

    if not isinstance(report_data, dict):
        raise ValueError("Report data must be a dictionary")

    destination = Path(output_path) if output_path else (
        config.INCIDENTS_OUTPUT_DIR / f"report_{incident_id}.md"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# Incident Intelligence Report",
        "",
        f"**Incident ID:** {incident_id}",
        f"**Generated at:** {datetime.now(timezone.utc).isoformat()}",
        "",
        "## 1. Incident Summary",
        "",
        f"- **Failure domain:** {classification.get('failure_domain', 'UNKNOWN')}",
        f"- **Severity:** {classification.get('severity', 'UNKNOWN')}",
        f"- **Is incident:** {classification.get('is_incident', False)}",
        f"- **Investigation mode:** {diagnosis.get('investigation_mode', 'Not available')}",
        "",
        "## 2. Root Cause Analysis",
        "",
        f"**Claim:** {root_cause.get('claim', 'Not available')}",
        "",
        f"- **Status:** {root_cause.get('status', 'UNKNOWN')}",
        f"- **Confidence:** {root_cause.get('confidence', 0)}/100",
        f"- **Evidence IDs:** {', '.join(root_cause.get('evidence_ids', [])) or 'None'}",
        "",
        f"**Confidence explanation:** {root_cause.get('confidence_explanation', 'Not available')}",
        "",
        "## 3. Investigation Hypotheses",
        "",
    ]

    for hypothesis in diagnosis.get("hypotheses", []):
        if not isinstance(hypothesis, dict):
            continue

        lines.extend([
            f"### {hypothesis.get('hypothesis_id', 'Unknown')} - "
            f"{hypothesis.get('failure_domain', 'UNKNOWN')}",
            "",
            f"- **Claim:** {hypothesis.get('claim', hypothesis.get('description', 'Not available'))}",
            f"- **Status:** {hypothesis.get('status', 'UNKNOWN')}",
            f"- **Supporting evidence:** {', '.join(hypothesis.get('supporting_evidence_ids', hypothesis.get('supporting_evidence', []))) or 'None'}",
            f"- **Contradicting evidence:** {', '.join(hypothesis.get('contradicting_evidence_ids', hypothesis.get('contradicting_evidence', []))) or 'None'}",
            f"- **Explanation:** {hypothesis.get('evaluation_explanation', hypothesis.get('explanation', 'Not available'))}",
            "",
        ])

    observations = report_data.get("confirmed_observations", [])

    if observations:
        lines.extend(["## 4. Confirmed Observations", ""])
        for observation in observations:
            if isinstance(observation, dict):
                lines.append(
                    f"- **[{observation.get('evidence_id', 'UNKNOWN')}]** "
                    f"({observation.get('source', 'UNKNOWN')}): "
                    f"{observation.get('observation', '')}"
                )
        lines.append("")

    lines.extend(["## 5. Incident Timeline", ""])

    timeline = diagnosis.get("timeline", [])

    if timeline:
        for event in timeline:
            if not isinstance(event, dict):
                continue

            lines.extend([
                f"### {event.get('timestamp', 'Unknown time')}",
                "",
            ])

            lines.extend(
                format_timeline_event(event.get("event", "Not available"))
            )

            evidence_ids = event.get("evidence_ids", [])
            lines.extend([
                f"- **Evidence IDs:** {', '.join(evidence_ids) if evidence_ids else 'None'}",
                "",
            ])
    else:
        lines.extend(["No timeline events available.", ""])

    actions = report_data.get(
        "recommended_actions",
        ["Review the affected service and supporting evidence before remediation."],
    )

    lines.extend(["## 6. Recommended Next Steps", ""])
    lines.extend(f"- {action}" for action in actions)

    missing = diagnosis.get("missing_information", [])

    lines.extend(["", "## 7. Missing Information", ""])

    if missing:
        lines.extend(f"- {item}" for item in missing)
    else:
        lines.append("- No missing information reported.")

    lines.extend([
        "",
        "---",
        "",
        "*Generated by the Incident Intelligence Framework.*",
    ])

    destination.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )

    return destination
