"""PERSON 2 PLACEHOLDER: Read-only tool to inspect JSONL metrics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import config


def read_metrics(
    metrics_path: Path = config.DEFAULT_METRICS_PATH,
    stage: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Read-only tool to retrieve pipeline metrics.

    TODO (Person 2): Implement metric retrieval and stage filtering.
    """
    raise NotImplementedError("Person 2 TODO: read_metrics() is not implemented yet.")
