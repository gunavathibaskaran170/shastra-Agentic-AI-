"""PERSON 3 MODULE: Human-readable Markdown incident report generator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config


def generate_markdown_report(
    diagnosis: dict[str, Any],
    output_path: Path | None = None,
    report_data: dict[str, Any] | None = None,
) -> Path:
    """Render a human-readable Markdown incident report."""
    incident_id = str(diagnosis.get("incident_id", "INC-UNKNOWN"))
    target_path = output_path or (config.INCIDENTS_OUTPUT_DIR / f"report_{incident_id}.md")
    target_path.parent.mkdir(parents=True, exist_ok=True)

    rc = diagnosis.get("root_cause", {})
    cls = diagnosis.get("classification", {})
    lines = [
        f"# Incident Investigation Report: {incident_id}",
        "",
        f"- **Failure Domain**: `{cls.get('failure_domain', 'UNKNOWN')}`",
        f"- **Severity**: `{cls.get('severity', 'UNKNOWN')}`",
        f"- **Investigation Mode**: `{diagnosis.get('investigation_mode', 'DETERMINISTIC_EVIDENCE_FALLBACK')}`",
        f"- **Confidence**: `{rc.get('confidence', 0)}%` ({rc.get('status', 'UNKNOWN')})",
        "",
        "## Root Cause Claim",
        f"{rc.get('claim', 'Insufficient evidence.')}",
        f"- Cited Evidence IDs: `{', '.join(rc.get('evidence_ids', [])) or 'None'}`",
        "",
        "## Confirmed Observations",
    ]
    for obs in (report_data or {}).get("confirmed_observations", []):
        lines.append(f"- **[{obs['evidence_id']}]** ({obs['source']}): {obs['observation']}")

    lines.extend(["", "## Candidate Hypotheses"])
    for hyp in diagnosis.get("hypotheses", []):
        lines.append(
            f"- **{hyp['hypothesis_id']}** [{hyp['status']}]: {hyp['description']} "
            f"(supporting={hyp.get('supporting_evidence', [])})"
        )

    lines.extend(["", "## Recommended Next Steps (Human Approval Required)"])
    for act in (report_data or {}).get("recommended_actions", ["Inspect affected hub/service before remediation."]):
        lines.append(f"- {act}")

    target_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target_path
