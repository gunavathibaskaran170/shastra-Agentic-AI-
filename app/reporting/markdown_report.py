
"""PERSON 3 MODULE: Human-readable Markdown incident report."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config


def _format_observation_text(raw_obs: Any) -> str:
    """Convert raw observation strings (including JSON blobs) into readable text."""
    parsed: Any = raw_obs
    if isinstance(raw_obs, str):
        stripped = raw_obs.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
            except (json.JSONDecodeError, TypeError):
                return raw_obs
        else:
            return raw_obs

    if not isinstance(parsed, dict):
        return str(parsed)

    # Dependency topology record
    if "services" in parsed and isinstance(parsed.get("services"), dict):
        pipeline = parsed.get("pipeline", "unknown pipeline")
        services = parsed["services"]
        names = ", ".join(str(k) for k in services.keys())
        return f"Pipeline '{pipeline}' dependency map ({len(services)} services: {names})"

    # Past incident context record
    if parsed.get("incident_id") and (parsed.get("summary") or parsed.get("description")):
        summary = parsed.get("summary") or parsed.get("description")
        domain = parsed.get("failure_domain") or parsed.get("anomaly_type") or "UNKNOWN"
        resolution = parsed.get("resolution_note")
        text = f"Past incident {parsed['incident_id']} ({domain}): {summary}"
        if resolution:
            text += f" — Resolution: {resolution}"
        return text

    msg = (
        parsed.get("message")
        or parsed.get("summary")
        or parsed.get("description")
        or parsed.get("resolution_note")
    )
    if msg:
        return str(msg)

    return "; ".join(f"{k}: {v}" for k, v in parsed.items() if v is not None)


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

    if "services" in raw_event and isinstance(raw_event.get("services"), dict):
        lines.append(f"- **Event:** {_format_observation_text(raw_event)}")
        return lines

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
                    f"{_format_observation_text(observation.get('observation', ''))}"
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

    # 8. Impact Analysis (Level 2)
    impact_wrapper = report_data.get("impact_analysis") or {}
    impact = impact_wrapper.get("impact", impact_wrapper) if isinstance(impact_wrapper, dict) else {}
    lines.extend(["", "## 8. Impact Analysis", ""])
    if impact:
        lines.append(f"- **Category:** {impact.get('category', 'UNKNOWN')}")
        lines.append(f"- **Severity:** {impact.get('severity', classification.get('severity', 'UNKNOWN'))}")
        aff_orders = impact.get("affected_orders")
        if isinstance(aff_orders, dict):
            lines.append(f"- **Affected orders:** {aff_orders.get('value')} (status: {aff_orders.get('status', 'UNKNOWN')})")
        rev = impact.get("revenue_impact")
        if isinstance(rev, dict):
            lines.append(
                f"- **Revenue impact:** {rev.get('value')} {rev.get('currency', '')} "
                f"(status: {rev.get('status', 'UNKNOWN')}, disruption_detected: {rev.get('disruption_detected', False)})"
            )
        aff_ship = impact.get("affected_shipments")
        if isinstance(aff_ship, dict):
            lines.append(f"- **Affected shipments:** {aff_ship.get('value')} (status: {aff_ship.get('status', 'UNKNOWN')})")
        elif impact_wrapper.get("affected_shipments") is not None:
            lines.append(f"- **Affected shipments:** {impact_wrapper.get('affected_shipments')}")
        hubs = impact.get("affected_hubs") or impact_wrapper.get("affected_hubs") or []
        if hubs:
            lines.append(f"- **Affected hubs:** {', '.join(str(h) for h in hubs)}")
        stages = impact.get("affected_stages") or []
        if stages:
            lines.append(f"- **Affected stages:** {', '.join(str(s) for s in stages)}")
        for lim in impact.get("limitations") or []:
            lines.append(f"- **Limitation:** {lim}")
    else:
        lines.append("- Impact analysis not attached to this report.")

    # 9. Advisory Remediation Plan (Level 2)
    rem_wrapper = report_data.get("remediation") or {}
    rem = rem_wrapper.get("remediation", rem_wrapper) if isinstance(rem_wrapper, dict) else {}
    lines.extend(["", "## 9. Advisory Remediation Plan", ""])
    if rem:
        lines.append(f"- **Execution mode:** {rem.get('execution_mode', 'ADVISORY_ONLY')}")
        lines.append(f"- **Requires human action:** {rem.get('requires_human_action', True)}")
        if rem.get("fault_profile"):
            lines.append(f"- **Fault profile:** {rem.get('fault_profile')}")
        for step in rem.get("proposed_steps") or []:
            if isinstance(step, dict):
                lines.append(
                    f"- **Step {step.get('step_number', '?')} [{step.get('priority', 'MEDIUM')}] "
                    f"{step.get('title', '')}:** {step.get('description', '')}"
                )
        risks = rem.get("risks") or []
        if risks:
            lines.extend(["", "### Risks", ""])
            for risk in risks:
                if isinstance(risk, dict):
                    lines.append(f"- **{risk.get('category', 'RISK')}:** {risk.get('description', '')}")
        checks = rem.get("validation") or []
        if checks:
            lines.extend(["", "### Validation Checks", ""])
            for chk in checks:
                if isinstance(chk, dict):
                    lines.append(f"- **{chk.get('check_id', 'CHECK')}:** {chk.get('description', '')}")
        rollbacks = rem.get("rollback") or []
        if rollbacks:
            lines.extend(["", "### Rollback Considerations (Manual Only)", ""])
            for rb in rollbacks:
                if isinstance(rb, dict):
                    lines.append(f"- **Step {rb.get('step', '?')}:** {rb.get('description', '')}")
    else:
        lines.append("- Remediation plan not attached to this report (advisory-only mode).")

    # 10. Human Approval Status (Level 2)
    approval = report_data.get("approval") or {}
    lines.extend(["", "## 10. Human Approval Status", ""])
    lines.append(f"- **Status:** {approval.get('approval_status', 'PENDING_APPROVAL')}")
    lines.append(f"- **Reviewer:** {approval.get('reviewer') or 'Pending review'}")
    lines.append(f"- **Decision timestamp:** {approval.get('updated_at') or 'N/A'}")
    lines.append(f"- **Comment:** {approval.get('decision_comment') or 'None'}")
    lines.append(f"- **Executed:** {approval.get('executed', False)} ({approval.get('execution_mode', 'HUMAN_DECISION_ONLY')})")
    audit_history = approval.get("audit_history") or []
    if audit_history:
        lines.extend(["", "### Approval Audit History", ""])
        for entry in audit_history:
            if isinstance(entry, dict):
                lines.append(
                    f"- `{entry.get('timestamp', 'Unknown')}` — **{entry.get('action', '')}** "
                    f"({entry.get('previous_status', '')} -> {entry.get('new_status', '')}) "
                    f"by **{entry.get('reviewer', 'Unknown')}**: {entry.get('comment', '')}"
                )

    # 11. Usage & Observability Summary (Level 2)
    usage = report_data.get("usage") or diagnosis.get("usage") or {}
    lines.extend(["", "## 11. Usage & Observability Summary", ""])
    lines.append(f"- **LLM mode:** {usage.get('llm_mode', 'offline_fallback')}")
    lines.append(f"- **Provider / Model:** {usage.get('provider', 'none')} / {usage.get('model', 'none')}")
    lines.append(f"- **LLM calls:** {usage.get('llm_calls', 0)}")
    lines.append(
        f"- **Tokens (input / output / total):** "
        f"{usage.get('input_tokens', 0)} / {usage.get('output_tokens', 0)} / {usage.get('total_tokens', 0)}"
    )
    lines.append(f"- **Investigation tool calls:** {usage.get('tool_calls_count', 0)}")
    by_src = usage.get("tool_calls_by_source") or {}
    if isinstance(by_src, dict) and by_src:
        src_summary = ", ".join(f"{k}={v}" for k, v in by_src.items())
        lines.append(f"- **Tool calls by source:** {src_summary}")
    ext_svcs = usage.get("external_services_used") or []
    lines.append(
        f"- **External services used:** {', '.join(str(s) for s in ext_svcs) if ext_svcs else 'None (offline)'}"
    )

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
