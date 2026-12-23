"""Read-only tool to inspect past incidents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def _load_records_from_file(path: Path) -> list[dict[str, Any]]:
    if path.suffix == ".jsonl":
        records: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
        return records

    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return []

    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def read_past_incidents(
    past_incidents_dir: Path = config.PAST_INCIDENTS_DIR,
    failure_domain: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Retrieve historical incident records from data/past_incidents/."""
    directory = Path(past_incidents_dir)
    if limit <= 0 or not directory.exists() or not directory.is_dir():
        return []

    target_domain = failure_domain.upper() if failure_domain else None
    results: list[dict[str, Any]] = []
    files = sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix in {".json", ".jsonl"}
    )

    for file_path in files:
        for record in _load_records_from_file(file_path):
            if target_domain and str(record.get("failure_domain", "")).upper() != target_domain:
                continue
            results.append(record)
            if len(results) >= limit:
                return results

    return results
