"""Tests for baseline learning, anomaly detection, false-positive handling, and signal format."""

from __future__ import annotations

from pathlib import Path

import pytest

import config
from app.detection.baseline import compute_baseline
from app.detection.detector import AnomalyDetector
from app.simulator.fault_injector import list_supported_faults
from app.simulator.pipeline import OrderRevenuePipeline


def _build_sample_baseline(tmp_path: Path) -> dict:
    pipeline = OrderRevenuePipeline(
        db_path=tmp_path / "base.db",
        logs_path=tmp_path / "base_logs.jsonl",
        metrics_path=tmp_path / "base_metrics.jsonl",
    )
    all_metrics = []
    for idx in range(5):
        res = pipeline.run(order_count=100, fault_type="none", seed=200 + idx, base_delay=0.01)
        all_metrics.extend(res.stage_metrics)
    return compute_baseline(all_metrics, pipeline_name=config.PIPELINE_NAME)


def test_baseline_calculation(tmp_path: Path) -> None:
    baseline = _build_sample_baseline(tmp_path)
    assert baseline["pipeline"] == config.PIPELINE_NAME
    for stage in ("ingest", "validate", "transform", "calculate_revenue", "store"):
        assert stage in baseline["stages"]
        assert baseline["stages"][stage]["rows_processed"]["mean"] == 100.0
        assert baseline["stages"][stage]["error_rate"]["mean"] == 0.0


def test_false_positive_handling_on_normal_run(tmp_path: Path) -> None:
    baseline = _build_sample_baseline(tmp_path)
    detector = AnomalyDetector(baseline)

    pipeline = OrderRevenuePipeline(
        db_path=tmp_path / "normal.db",
        logs_path=tmp_path / "normal_logs.jsonl",
        metrics_path=tmp_path / "normal_metrics.jsonl",
    )
    normal_run = pipeline.run(order_count=100, fault_type="none", seed=999, base_delay=0.01)
    detection = detector.detect(normal_run.stage_metrics)
    assert detection.is_anomaly is False
    assert detection.signal is None

    # Minor duration jitter should not trigger a false positive
    jittered = [dict(m) for m in normal_run.stage_metrics]
    jittered[2]["duration_seconds"] = jittered[2]["duration_seconds"] + 0.25
    jitter_detection = detector.detect(jittered)
    assert jitter_detection.is_anomaly is False


@pytest.mark.parametrize("fault_name", list_supported_faults())
def test_anomaly_detection_for_all_faults(tmp_path: Path, fault_name: str) -> None:
    baseline = _build_sample_baseline(tmp_path)
    detector = AnomalyDetector(baseline)

    pipeline = OrderRevenuePipeline(
        db_path=tmp_path / f"{fault_name}.db",
        logs_path=tmp_path / f"{fault_name}_logs.jsonl",
        metrics_path=tmp_path / f"{fault_name}_metrics.jsonl",
    )
    fault_run = pipeline.run(order_count=100, fault_type=fault_name, base_delay=0.01)
    detection = detector.detect(fault_run.stage_metrics, incident_id="INC-TEST-001")

    assert detection.is_anomaly is True
    assert detection.signal is not None
    signal = detection.signal
    assert signal["incident_id"] == "INC-TEST-001"
    assert signal["signal_type"] == "anomaly"
    assert signal["severity_hint"] in config.ALLOWED_SEVERITIES
    assert len(signal["observations"]) >= 1
    assert "root_cause" not in signal
