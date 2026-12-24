"""PERSON 2 TOOL: Read-only tool to inspect service dependencies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def read_dependencies(dependencies_dir: Path = config.DEPENDENCIES_DIR) -> dict[str, Any]:
    """Read-only tool to retrieve service dependency graphs."""
    if not dependencies_dir.exists():
        return {}
    merged: dict[str, Any] = {}
    for file_path in sorted(dependencies_dir.glob("*.json")):
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            merged.update(data)
    return merged
