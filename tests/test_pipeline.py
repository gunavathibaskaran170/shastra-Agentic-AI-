"""Tests for simulated order generation, validation, pipeline execution, and fault injection."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.simulator.fault_injector import list_supported_faults
from app.simulator.metrics_generator import read_records_jsonl
from app.simulator.pipeline import (
    OrderRevenuePipeline,
    generate_sample_orders,
    validate_orders,
)


def test_order_generation_count_and_fields() -> None:
    orders = generate_sample_orders(count=120, seed=1)
    assert len(orders) == 120
    sample = orders[0]
    for field in ("order_id", "customer_id", "customer_region", "quantity", "unit_price", "currency", "created_at"):
        assert field in sample


def test_data_validation_filters_invalid_orders() -> None:
    orders = [
        {
            "order_id": "ORD-00001",
            "customer_id": "CUST-1001",
            "customer_region": "APAC",
            "quantity": 2,
            "unit_price": 50.0,
            "currency": "USD",
            "created_at": "2026-12-23T10:00:00Z",
        },
        {
            "order_id": None,
            "customer_id": "CUST-1002",
            "customer_region": "NA",
            "quantity": -1,
            "unit_price": "bad",
            "currency": "XYZ",
            "created_at": "2026-12-23T10:00:01Z",
        },
    ]
    valid, errors = validate_orders(orders)
    assert len(valid) == 1
    assert len(errors) == 1


def test_normal_pipeline_execution(tmp_path: Path) -> None:
    pipeline = OrderRevenuePipeline(
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
    )
    result = pipeline.run(order_count=100, fault_type="none", base_delay=0.01)
    assert result.status == "SUCCESS"
    assert result.orders_generated == 100
    assert result.valid_orders == 100
    assert result.transformed_orders == 100
    assert result.stored_orders == 100
    assert result.total_revenue > 0

    with sqlite3.connect(result.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM processed_orders").fetchone()[0]
    assert count == 100

    logs = read_records_jsonl(result.logs_path)
    metrics = read_records_jsonl(result.metrics_path)
    assert len(logs) >= 5
    assert len(metrics) == 5
    for m in metrics:
        assert 0.0 <= m["error_rate"] <= 1.0
        assert m["timestamp"].endswith("Z")


@pytest.mark.parametrize("fault_name", list_supported_faults())
def test_all_fault_injection_scenarios(tmp_path: Path, fault_name: str) -> None:
    pipeline = OrderRevenuePipeline(
        db_path=tmp_path / f"{fault_name}.db",
        logs_path=tmp_path / f"{fault_name}_logs.jsonl",
        metrics_path=tmp_path / f"{fault_name}_metrics.jsonl",
    )
    result = pipeline.run(order_count=100, fault_type=fault_name, base_delay=0.01)
    assert result.fault_type == fault_name

    # Verify JSONL validity on every line
    for path in (result.logs_path, result.metrics_path):
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) > 0
        for line in lines:
            parsed = json.loads(line)
            assert isinstance(parsed, dict)

    if fault_name == "slow_processing":
        transform_metric = next(m for m in result.stage_metrics if m["stage"] == "transform")
        assert transform_metric["duration_seconds"] > 3.0
    elif fault_name == "invalid_input":
        assert result.valid_orders == 0
        assert result.errors
    else:
        assert result.status == "FAILED"
        assert result.stored_orders == 0
        assert result.errors
