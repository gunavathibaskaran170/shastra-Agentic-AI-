"""Setup script to generate normal baseline data and sample operational context."""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Allow running directly via `python scripts/setup_demo.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from app.detection.baseline import build_baseline_from_jsonl
from app.simulator.pipeline import OrderRevenuePipeline


def seed_supporting_context() -> None:
    """Create sample changes, dependencies, and past_incidents files for demo/investigation."""
    changes_file = config.CHANGES_DIR / "recent_changes.json"
    dependencies_file = config.DEPENDENCIES_DIR / "service_dependencies.json"
    past_incidents_file = config.PAST_INCIDENTS_DIR / "past_incidents.json"

    changes_data = [
        {
            "change_id": "CHG-1042",
            "timestamp": "2026-12-23T09:45:00Z",
            "service": "order-ingestion",
            "author": "data-eng-ci",
            "summary": "Updated upstream order payload serializer v2.4",
            "files_changed": ["ingest/order_serializer.py"],
        },
        {
            "change_id": "CHG-1043",
            "timestamp": "2026-12-23T09:50:00Z",
            "service": "tax-enrichment-client",
            "author": "platform-ops",
            "summary": "Adjusted HTTP timeout threshold from 10s to 5s",
            "files_changed": ["clients/tax_api.py"],
        },
    ]

    dependencies_data = {
        "pipeline": "revenue_pipeline",
        "services": {
            "order-ingestion": ["orders-upstream-feed"],
            "order-validator": ["order-ingestion"],
            "order-transformer": ["order-validator", "tax-enrichment-client"],
            "revenue-calculator": ["order-transformer"],
            "sqlite-order-writer": ["revenue-calculator", "orders.db"],
        },
    }

    past_incidents_data = [
        {
            "incident_id": "INC-2026-000",
            "timestamp": "2026-11-15T14:20:00Z",
            "failure_domain": "SCHEMA",
            "summary": "Upstream serializer dropped region field causing 100% transform failure",
            "resolution_note": "Restored customer_region field in upstream contract",
        }
    ]

    changes_file.write_text(json.dumps(changes_data, indent=2), encoding="utf-8")
    dependencies_file.write_text(json.dumps(dependencies_data, indent=2), encoding="utf-8")
    past_incidents_file.write_text(json.dumps(past_incidents_data, indent=2), encoding="utf-8")


def setup_demo(normal_runs: int = 5, order_count: int = config.DEFAULT_ORDER_COUNT) -> dict:
    """Run normal pipeline executions to establish baseline and seed context data."""
    config.ensure_directories()
    seed_supporting_context()

    normal_metrics_path = config.METRICS_DIR / "normal_baseline_metrics.jsonl"
    normal_logs_path = config.LOGS_DIR / "normal_baseline_logs.jsonl"

    pipeline = OrderRevenuePipeline(
        logs_path=normal_logs_path,
        metrics_path=normal_metrics_path,
    )

    for idx in range(normal_runs):
        pipeline.run(
            order_count=order_count,
            fault_type="none",
            seed=100 + idx,
            append_telemetry=(idx > 0),
        )

    baseline = build_baseline_from_jsonl(
        metrics_path=normal_metrics_path,
        output_path=config.DEFAULT_BASELINE_PATH,
        pipeline_name=config.PIPELINE_NAME,
    )
    return baseline


if __name__ == "__main__":
    result = setup_demo()
    print(f"Demo setup complete. Baseline saved to {config.DEFAULT_BASELINE_PATH}")
    print(f"Stages baselined: {', '.join(result['stages'].keys())}")
