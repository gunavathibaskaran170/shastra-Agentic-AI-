"""Read-only tool to inspect service dependencies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config


def read_dependencies(dependencies_dir: Path = config.DEPENDENCIES_DIR) -> dict[str, Any]:
    """Load the service dependency graph from data/dependencies/."""
    directory = Path(dependencies_dir)
    if not directory.exists() or not directory.is_dir():
        return {}

    preferred = [
        directory / "service_dependencies.json",
        directory / "dependencies.json",
    ]
    candidates = preferred + sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix == ".json" and p not in preferred
    )

    for path in candidates:
        if not path.exists() or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload

    return {}
