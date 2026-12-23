"""Baseline learning and persistence for pipeline metrics."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.simulator.metrics_generator import read_records_jsonl, utc_now_iso

TRACKED_METRICS: tuple[str, ...] = ("rows_processed", "error_rate", "duration_seconds")


def _compute_stats(values: list[float]) -> dict[str, float]:
    """Compute mean, standard deviation, min, and max for a non-empty list of floats."""
    n = len(values)
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / max(1, n)
    std = math.sqrt(variance)
    return {
        "mean": round(mean, 4),
        "std": round(std, 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "count": n,
    }


def compute_baseline(metrics: list[dict[str, Any]], pipeline_name: str = "revenue_pipeline") -> dict[str, Any]:
    """Calculate normal operating ranges per stage from normal metric records."""
    if not metrics:
        raise ValueError("Cannot compute baseline from empty metrics list")

    grouped: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for record in metrics:
        if record.get("pipeline") and record["pipeline"] != pipeline_name:
            continue
        stage = str(record.get("stage", "unknown"))
        for metric_name in TRACKED_METRICS:
            if metric_name in record:
                grouped[stage][metric_name].append(float(record[metric_name]))

    if not grouped:
        raise ValueError(f"No matching metrics found for pipeline '{pipeline_name}'")

    stages: dict[str, dict[str, dict[str, float]]] = {}
    for stage, metric_map in grouped.items():
        stages[stage] = {
            metric_name: _compute_stats(values)
            for metric_name, values in metric_map.items()
            if values
        }

    return {
        "pipeline": pipeline_name,
        "generated_at": utc_now_iso(),
        "stages": stages,
    }


def save_baseline(baseline: dict[str, Any], path: Path) -> None:
    """Save baseline dictionary to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(baseline, handle, indent=2)


def load_baseline(path: Path) -> dict[str, Any]:
    """Load baseline dictionary from JSON."""
    if not path.exists():
        raise FileNotFoundError(f"Baseline file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_baseline_from_jsonl(
    metrics_path: Path,
    output_path: Path,
    pipeline_name: str = "revenue_pipeline",
) -> dict[str, Any]:
    """Read normal metrics from JSONL, compute baseline, and save it."""
    records = read_records_jsonl(metrics_path)
    baseline = compute_baseline(records, pipeline_name=pipeline_name)
    save_baseline(baseline, output_path)
    return baseline
