"""PERSON 2 TOOL: Read-only tool to inspect recent system changes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config
from app.security.masking import mask_record


def read_changes(changes_dir: Path = config.CHANGES_DIR) -> list[dict[str, Any]]:
    """Read-only tool to retrieve recent deployments or config changes."""
    if not changes_dir.exists():
        return []
    changes: list[dict[str, Any]] = []
    for file_path in sorted(changes_dir.glob("*.json")):
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            changes.extend(data)
        elif isinstance(data, dict):
            changes.append(data)
    return mask_record(changes)
