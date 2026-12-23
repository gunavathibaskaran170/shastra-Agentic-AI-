from __future__ import annotations

import json
from hashlib import sha256
from typing import Any

from app.tools.read_changes import read_changes
from app.tools.read_dependencies import read_dependencies
from app.tools.read_incidents import read_past_incidents
from app.tools.read_logs import read_logs
from app.tools.read_metrics import read_metrics

try:
    from app.security.masking import mask_record, mask_sensitive_text
except ImportError:
    mask_record = None
    mask_sensitive_text = None


def collect_evidence(
    signal: dict[str, Any], trace: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    calls = (
        ("logs", read_logs, {}),
        ("metrics", read_metrics, {"pipeline": signal.get("pipeline")}),
        ("changes", read_changes, {}),
        ("dependencies", read_dependencies, {}),
        ("incidents", read_past_incidents, {}),
    )
    for source, tool, arguments in calls:
        if trace is not None:
            trace.append({"step": "tool_called", "source_type": source})
        try:
            result = tool(**arguments)
        except Exception:
            if trace is not None:
                trace.append({"step": "tool_error", "source_type": source})
            continue
        records = [result] if isinstance(result, dict) else result
        ids = []
        for raw_record in records or []:
            if not isinstance(raw_record, dict) or not raw_record or raw_record.get("retrieved") is False:
                continue
            record = mask_record(raw_record) if mask_record is not None else raw_record
            serialized = json.dumps(record, sort_keys=True, ensure_ascii=False)
            source_id = next(
                (record[key] for key in ("source_record_id", "event_id", "metric_id", "change_id", "incident_id", "id")
                 if record.get(key)), None
            )
            if source_id is None:
                source_id = f"{source}:{sha256(serialized.encode()).hexdigest()[:16]}"
            evidence_id = f"EV{len(evidence) + 1:03d}"
            evidence.append({
                "evidence_id": evidence_id,
                "incident_id": signal.get("incident_id"),
                "source_type": source,
                "source_record_id": source_id,
                "timestamp": record.get("timestamp"),
                "observation": record.get("observation", mask_sensitive_text(serialized) if mask_sensitive_text is not None else serialized),
                "relevance": record.get("relevance", "Current telemetry" if source in ("logs", "metrics") else "Context for investigation"),
                "retrieved": True,
                "record": record,
            })
            ids.append(evidence_id)
        if trace is not None:
            trace.append({"step": "evidence_retrieved" if ids else "missing_data",
                          "source_type": source, "evidence_ids": ids})
    return evidence
