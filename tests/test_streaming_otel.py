"""Tests for continuous real-time order streaming, fault injection, OpenTelemetry, and Person 2 compatibility."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import config
from app.agent.orchestrator import InvestigationAgent
from app.observability.telemetry import PipelineTelemetry, create_in_memory_telemetry
from app.simulator.stream_pipeline import (
    SOURCE_FAULT_DEMO,
    SOURCE_LOCAL_DEMO,
    ContinuousOrderPipeline,
    OrderEventProducer,
)


def _extract_metric_sums(reader) -> dict[str, float]:
    """Read cumulative metric sums/counts from an InMemoryMetricReader."""
    data = reader.get_metrics_data()
    totals: dict[str, float] = {}
    if data is None:
        return totals
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for metric in sm.metrics:
                total = 0.0
                for dp in metric.data.data_points:
                    if hasattr(dp, "value"):
                        total += float(dp.value)
                    elif hasattr(dp, "sum"):
                        total += float(dp.sum)
                totals[metric.name] = total
    return totals


def test_producer_generates_unique_labeled_events() -> None:
    producer = OrderEventProducer(seed=123)
    e1 = producer.next_event()
    e2 = producer.next_event(fault_type="api_timeout")

    assert e1["event_id"] != e2["event_id"]
    assert e1["order_id"] != e2["order_id"]
    assert e1["timestamp"].endswith("Z")
    assert e1["source"] == SOURCE_LOCAL_DEMO
    assert e2["source"] == SOURCE_FAULT_DEMO
    for required in ("event_id", "timestamp", "order_id", "amount", "quantity", "product_category", "source", "event_type"):
        assert required in e1


def test_continuous_streaming_normal_and_otel_metrics(tmp_path: Path) -> None:
    telemetry, reader = create_in_memory_telemetry()
    pipeline = ContinuousOrderPipeline(
        events_per_second=20.0,
        fault_type="none",
        window_size=5,
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
        signal_path=tmp_path / "signal.json",
        telemetry=telemetry,
        seed=42,
    )

    stats = pipeline.run(max_events=5)
    assert stats.events_received == 5
    assert stats.events_validated == 5
    assert stats.events_processed == 5
    assert stats.events_rejected == 0
    assert stats.events_failed == 0
    assert stats.incidents_detected == 0
    assert not (tmp_path / "signal.json").exists()

    otel_metrics = _extract_metric_sums(reader)
    assert otel_metrics["events_received_total"] == 5.0
    assert otel_metrics["events_validated_total"] == 5.0
    assert otel_metrics["events_processed_total"] == 5.0
    assert otel_metrics["processing_duration_ms"] > 0.0


def test_continuous_streaming_graceful_stop(tmp_path: Path) -> None:
    telemetry, _ = create_in_memory_telemetry()
    pipeline = ContinuousOrderPipeline(
        events_per_second=5.0,
        window_size=2,
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
        signal_path=tmp_path / "signal.json",
        telemetry=telemetry,
        persist_jsonl=False,
    )

    t = threading.Thread(target=pipeline.run, daemon=True)
    t.start()
    time.sleep(0.55)
    pipeline.stop()
    t.join(timeout=3.0)

    assert not t.is_alive()
    stats = pipeline.get_stats()
    assert stats.running is False
    assert stats.events_received >= 2


def test_fault_injection_invalid_input_and_person2_signal_compatibility(tmp_path: Path) -> None:
    telemetry, reader = create_in_memory_telemetry()
    signal_path = tmp_path / "signal.json"
    pipeline = ContinuousOrderPipeline(
        events_per_second=20.0,
        fault_type="invalid_input",
        window_size=3,
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
        signal_path=signal_path,
        telemetry=telemetry,
    )

    stats = pipeline.run(max_events=3)
    assert stats.events_rejected == 3
    assert stats.events_processed == 0
    assert stats.incidents_detected >= 1
    assert signal_path.exists()

    signal_payload = json.loads(signal_path.read_text(encoding="utf-8"))
    for key in ("schema_version", "incident_id", "timestamp", "status", "severity_hint", "observations"):
        assert key in signal_payload

    # Verify Person 2 InvestigationAgent accepts the streaming signal unchanged
    diagnosis = InvestigationAgent().investigate(signal_payload)
    assert diagnosis["incident_id"] == signal_payload["incident_id"]
    assert diagnosis["validation"]["is_valid"] is True

    otel_metrics = _extract_metric_sums(reader)
    assert otel_metrics["events_rejected_total"] == 3.0


def test_fault_injection_slow_processing_increases_latency(tmp_path: Path) -> None:
    telemetry, reader = create_in_memory_telemetry()
    pipeline = ContinuousOrderPipeline(
        events_per_second=20.0,
        fault_type="slow_processing",
        slow_delay_seconds=0.15,
        window_size=2,
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
        signal_path=tmp_path / "signal.json",
        telemetry=telemetry,
    )

    stats = pipeline.run(max_events=2)
    assert stats.events_processed == 2
    assert stats.last_latency_ms >= 250.0  # 0.15s transform + 0.15s calculate_revenue

    otel_metrics = _extract_metric_sums(reader)
    assert otel_metrics["processing_duration_ms"] >= 500.0


def test_fault_injection_api_and_db_failures(tmp_path: Path) -> None:
    for fault in ("api_timeout", "db_connection_failure", "missing_column"):
        telemetry, reader = create_in_memory_telemetry()
        sig_path = tmp_path / f"signal_{fault}.json"
        pipeline = ContinuousOrderPipeline(
            events_per_second=20.0,
            fault_type=fault,
            window_size=2,
            db_path=tmp_path / f"orders_{fault}.db",
            logs_path=tmp_path / f"logs_{fault}.jsonl",
            metrics_path=tmp_path / f"metrics_{fault}.jsonl",
            signal_path=sig_path,
            telemetry=telemetry,
        )
        stats = pipeline.run(max_events=2)
        assert stats.events_failed == 2
        assert stats.incidents_detected >= 1
        assert sig_path.exists()
        assert _extract_metric_sums(reader)["events_failed_total"] == 2.0


def test_business_pipeline_continues_when_otlp_endpoint_unreachable(tmp_path: Path) -> None:
    telemetry = PipelineTelemetry(
        otlp_endpoint="http://127.0.0.1:59999/v1/metrics",
        export_interval_ms=500,
        enable_otlp=True,
    )
    pipeline = ContinuousOrderPipeline(
        events_per_second=20.0,
        fault_type="none",
        window_size=3,
        db_path=tmp_path / "orders.db",
        logs_path=tmp_path / "logs.jsonl",
        metrics_path=tmp_path / "metrics.jsonl",
        signal_path=tmp_path / "signal.json",
        telemetry=telemetry,
    )

    stats = pipeline.run(max_events=3)
    assert stats.events_processed == 3
    assert stats.events_failed == 0


def test_grafana_dashboard_json_uses_only_implemented_metrics() -> None:
    dashboard_path = config.BASE_DIR / "dashboards" / "grafana_incident_intelligence_dashboard.json"
    assert dashboard_path.exists()
    dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))

    allowed_metrics = (
        "events_received_total",
        "events_validated_total",
        "events_processed_total",
        "events_failed_total",
        "events_rejected_total",
        "stream_reconnects_total",
        "processing_duration_ms_sum",
        "processing_duration_ms_count",
        "processing_duration_ms_bucket",
        "pipeline_running",
        "source_connected",
    )
    panels = dashboard["panels"]
    row_titles = [p["title"] for p in panels if p.get("type") == "row"]
    assert any("A. Live Source Monitoring" in t for t in row_titles)
    assert any("B. Pipeline Performance" in t for t in row_titles)
    assert any("C. Data Quality" in t for t in row_titles)
    assert any("D. Incident Monitoring" in t for t in row_titles)

    exprs = [
        target["expr"]
        for panel in panels
        for target in panel.get("targets", [])
        if "expr" in target
    ]
    assert len(exprs) >= 10
    for expr in exprs:
        assert any(metric in expr for metric in allowed_metrics), f"Unexpected metric in query: {expr}"