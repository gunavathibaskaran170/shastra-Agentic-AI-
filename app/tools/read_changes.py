"""Read-only tool to inspect recent system changes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.security.masking import mask_record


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


def read_changes(
    changes_dir: Path = config.CHANGES_DIR,
    service: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Retrieve recent deployment or configuration change records."""
    directory = Path(changes_dir)
    if limit <= 0 or not directory.exists() or not directory.is_dir():
        return []

    results: list[dict[str, Any]] = []
    files = sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix in {".json", ".jsonl"}
    )

    for file_path in files:
        for record in _load_records_from_file(file_path):
            if service and record.get("service") != service:
                continue
            results.append(record)
            if len(results) >= limit:
                return mask_record(results)

    return mask_record(results)
