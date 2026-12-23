"""Validate generated JSONL logs/metrics and JSON signal contracts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from app.simulator.metrics_generator import read_records_jsonl

REQUIRED_LOG_KEYS = {"event_id", "timestamp", "service", "level", "message"}
REQUIRED_METRIC_KEYS = {
    "timestamp",
    "pipeline",
    "stage",
    "rows_processed",
    "error_rate",
    "duration_seconds",
}
REQUIRED_SIGNAL_KEYS = {
    "incident_id",
    "timestamp",
    "source",
    "pipeline",
    "stage",
    "signal_type",
    "observations",
    "severity_hint",
    "related_sources",
}


def validate_logs_jsonl(path: Path) -> list[str]:
    """Return list of validation errors for logs JSONL."""
    errors: list[str] = []
    if not path.exists():
        return [f"Logs file missing: {path}"]
    records = read_records_jsonl(path)
    if not records:
        return [f"Logs file is empty: {path}"]
    for idx, rec in enumerate(records, start=1):
        missing = REQUIRED_LOG_KEYS - set(rec.keys())
        if missing:
            errors.append(f"Log line {idx} missing keys: {sorted(missing)}")
    return errors


def validate_metrics_jsonl(path: Path) -> list[str]:
    """Return list of validation errors for metrics JSONL."""
    errors: list[str] = []
    if not path.exists():
        return [f"Metrics file missing: {path}"]
    records = read_records_jsonl(path)
    if not records:
        return [f"Metrics file is empty: {path}"]
    for idx, rec in enumerate(records, start=1):
        missing = REQUIRED_METRIC_KEYS - set(rec.keys())
        if missing:
            errors.append(f"Metric line {idx} missing keys: {sorted(missing)}")
            continue
        err_rate = rec.get("error_rate")
        if not isinstance(err_rate, (int, float)) or not (0.0 <= err_rate <= 1.0):
            errors.append(f"Metric line {idx} invalid error_rate: {err_rate}")
    return errors


def validate_signal_json(path: Path) -> list[str]:
    """Return list of validation errors for incident signal JSON."""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = REQUIRED_SIGNAL_KEYS - set(data.keys())
    if missing:
        return [f"Signal JSON missing keys: {sorted(missing)}"]
    if data.get("severity_hint") not in config.ALLOWED_SEVERITIES:
        return [f"Signal JSON invalid severity_hint: {data.get('severity_hint')}"]
    return []


def main() -> int:
    errors: list[str] = []
    errors.extend(validate_logs_jsonl(config.DEFAULT_LOGS_PATH))
    errors.extend(validate_metrics_jsonl(config.DEFAULT_METRICS_PATH))
    errors.extend(validate_signal_json(config.DEFAULT_SIGNAL_PATH))

    if errors:
        print("Validation failed:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("All generated logs, metrics, and signal files are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
